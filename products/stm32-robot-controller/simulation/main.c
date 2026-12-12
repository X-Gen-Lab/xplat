#include "bridge.h"
#include <stdio.h>

#define CHECK(condition)                                                       \
    do {                                                                       \
        if (!(condition)) {                                                    \
            fprintf(stderr, "failed at %d\n", __LINE__);                       \
            return 1;                                                          \
        }                                                                      \
    } while (0)

typedef struct {
    drive_message report;
    uint32_t received;
    bool online;
} peer;

static controller nodes[NODE_COUNT];
static robot_bridge gateway;
static peer linux_nodes[NODE_COUNT];

/* Independent input vector. These are raw counts, never the requested speed.
 * The physical endpoints use their own node_apply implementation. */
static uint16_t samples[NODE_COUNT] = {1, 1, 381, 466};

static bool route(const drive_message* input, unsigned side, uint32_t now,
                  drive_message* output, bool damaged) {
    uint8_t wire[WIRE_SIZE], body[BODY_SIZE];
    size_t n = drive_encode(input, wire), size = 0;
    bridge_output tx;
    xplat_link_rx rx;
    if (!n || !xplat_link_init(&rx, body, sizeof body))
        return false;
    if (damaged)
        wire[3] ^= 1;
    for (size_t k = 0; k < n; ++k)
        if (bridge_feed(&gateway, side, wire[k], now, &tx) != (k + 1 == n))
            return false;
    if (tx.destination != (side ^ 1u) || !tx.count || tx.count > WIRE_SIZE)
        return false;
    for (size_t k = 0; k < tx.count; ++k) {
        xplat_link_event event = xplat_link_feed(&rx, tx.wire[k], &size);
        if (event != (k + 1 == tx.count ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE))
            return false;
    }
    return drive_decode(body, size, output);
}

static bool consume(const drive_message* command, const drive_message* report,
                    uint32_t now) {
    if (report->type != REPORT || report->node != command->node)
        return false;
    peer* destination = &linux_nodes[report->node - 1];
    int state = report->velocity.angular;
    if (command->type != STOP &&
        (report->session != command->session ||
         report->velocity.sequence != command->velocity.sequence ||
         (destination->online && destination->report.ticket == report->ticket &&
          destination->report.session == report->session)))
        return false;
    *destination = (peer){*report, now, true};
    switch (command->type) {
        case CONNECT:
            return state == READY;
        case ARM:
            return state == ARMED;
        case DRIVE:
            return state == RUNNING;
        case STOP:
            return state == OFFLINE || state == TRIPPED;
        default:
            return false;
    }
}

/* The controller responds even when it rejected the command. The Linux
 * decision is made from bytes returned across the bridge, never a local
 * controller_accept result or a synthesized heartbeat. */
static bool deliver(const drive_message* input, uint32_t now) {
    drive_message command, report;
    if (!route(input, LINUX_SIDE, now, &command, false))
        return false;
    unsigned slot = command.node - 1;
    controller* s = &nodes[slot];
    (void)controller_accept(s, &command, now);
    drive_message reply = controller_status(s, samples[slot]);
    return route(&reply, MCU_SIDE, now, &report, false) &&
           consume(input, &report, now);
}

static bool session(uint16_t id, uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message message = {node, CONNECT, id, 0, {UINT32_MAX, 0, 0}};
        if (!deliver(&message, now))
            return false;
        message.type = ARM;
        message.velocity.sequence = 0;
        message.ticket = linux_nodes[node - 1].report.ticket;
        if (!deliver(&message, now + 1))
            return false;
    }
    return true;
}

static drive_message setpoint(uint8_t node) {
    const drive_message* s = &linux_nodes[node - 1].report;
    return (drive_message){node,
                           DRIVE,
                           s->session,
                           s->ticket,
                           {s->velocity.sequence + 1, 200, 100}};
}

static bool stop_all(uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message stop = {.node = node, .type = STOP};
        if (!deliver(&stop, now))
            return false;
    }
    for (unsigned i = 0; i < NODE_COUNT; ++i)
        if (nodes[i].demand)
            return false;
    return true;
}

static bool running(uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message motion = setpoint(node);
        if (!deliver(&motion, now))
            return false;
    }
    return nodes[LEFT - 1].demand == 175 && nodes[RIGHT - 1].demand == 225 &&
           linux_nodes[LEFT - 1].report.velocity.linear == samples[LEFT - 1] &&
           linux_nodes[RIGHT - 1].report.velocity.linear == samples[RIGHT - 1];
}

int main(void) {
    CHECK(bridge_open(&gateway));
    for (uint8_t node = POWER; node <= RIGHT; node++)
        CHECK(controller_start(&nodes[node - 1], node, 1UL << 16));
    CHECK(session(7, UINT32_MAX - 5) && running(1));
    drive_message first = setpoint(LEFT), bad;
    CHECK(!route(&first, LINUX_SIDE, 2, &bad, true));
    CHECK(!route(&first, MCU_SIDE, 2, &bad, false));
    CHECK(!route(&linux_nodes[0].report, LINUX_SIDE, 2, &bad, false));
    CHECK(!controller_accept(&nodes[RIGHT - 1], &first, 2));
    CHECK(deliver(&first, 3) && !deliver(&first, 4));

    /* Simulate a lost report and unrelated, corrupt and late replies. */
    drive_message stale = setpoint(RIGHT), pending;
    CHECK(route(&stale, LINUX_SIDE, 5, &pending, false));
    CHECK(!route(&first, LINUX_SIDE, 5, &bad, false));
    CHECK(!route(&linux_nodes[0].report, MCU_SIDE, 5, &bad, false));
    CHECK(!route(&linux_nodes[RIGHT - 1].report, MCU_SIDE, 5, &bad, false));
    CHECK(!bridge_expire(&gateway, 4 + BRIDGE_TIMEOUT_MS));
    CHECK(bridge_expire(&gateway, 5 + BRIDGE_TIMEOUT_MS));
    CHECK(!route(&linux_nodes[RIGHT - 1].report, MCU_SIDE, 300, &bad, false));
    CHECK(gateway.timeouts == 1);
    for (unsigned i = 0; i < NODE_COUNT; ++i) {
        controller_tick(&nodes[i], 5 + LEASE_MS, false);
        if (5 + LEASE_MS - linux_nodes[i].received >= LEASE_MS)
            linux_nodes[i].online = false;
        CHECK(!linux_nodes[i].online && !nodes[i].demand &&
              nodes[i].timeouts == 1);
    }
    CHECK(!deliver(&stale, 606) && stop_all(607));
    CHECK(session(8, 700) && running(702) && !deliver(&stale, 703));
    CHECK(stop_all(704) && session(9, 800) && running(802));
    drive_message queued = setpoint(LEFT);
    CHECK(controller_start(&nodes[LEFT - 1], LEFT, 2UL << 16));
    CHECK(!deliver(&queued, 803) && stop_all(804));
    CHECK(session(10, 900) && running(902));
    CHECK(linux_nodes[LEFT - 1].report.ticket == (2UL << 16) + 3);
    controller_tick(&nodes[LEFT - 1], 903, true);
    drive_message motion = setpoint(LEFT);
    CHECK(!deliver(&motion, 904) && stop_all(905));
    CHECK(linux_nodes[LEFT - 1].report.velocity.angular == TRIPPED);
    CHECK(session(11, 1000) && running(1002));
    drive_message invalid = setpoint(RIGHT);
    invalid.velocity.linear = -1;
    CHECK(!deliver(&invalid, 1003) && stop_all(1004));
    CHECK(linux_nodes[RIGHT - 1].report.velocity.angular == TRIPPED);
    samples[LEFT - 1] = 0x37d;
    samples[RIGHT - 1] = 0x47e;
    CHECK(session(12, 1100) && running(1102));
    printf("nodes=4 gateway_online=%u timeouts=%lu left=%u right=%u "
           "current=%d,%d\n",
           linux_nodes[CHASSIS - 1].online ? 1U : 0U,
           (unsigned long)gateway.timeouts, (unsigned)nodes[LEFT - 1].demand,
           (unsigned)nodes[RIGHT - 1].demand,
           linux_nodes[LEFT - 1].report.velocity.linear,
           linux_nodes[RIGHT - 1].report.velocity.linear);
    return 0;
}
