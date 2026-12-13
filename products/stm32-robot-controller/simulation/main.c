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
    uint32_t received, issued;
    uint16_t attempted;
    bool online;
} peer;

static controller nodes[NODE_COUNT];
static robot_bridge gateway;
static peer linux_nodes[NODE_COUNT];
static struct {
    drive_message command;
    uint32_t sent;
    bool active;
} pending;

/* Exactly one owner of the half-duplex bus. Losing a transaction is not
 * evidence of the device state. Keep the last identity only to request STOP. */
static void expire(uint32_t now) {
    if (pending.active && now - pending.sent >= BRIDGE_TIMEOUT_MS) {
        linux_nodes[pending.command.node - 1].online = false;
        pending.active = false;
    }
    for (unsigned i = 0; i < NODE_COUNT; ++i)
        if (now - linux_nodes[i].received >= LEASE_MS)
            linux_nodes[i].online = false;
}

static bool prepare(drive_message* request, uint32_t now) {
    expire(now);
    if (request->node < POWER || request->node > RIGHT)
        return false;
    peer* target = &linux_nodes[request->node - 1];
    if (request->type == STOP) {
        /* Never recycle a sequence on a retry, including a lost request. */
        request->session = target->attempted;
        request->ticket = target->attempted == target->report.session
                              ? target->report.ticket
                              : 0;
        request->velocity = (xplat_velocity_t){++target->issued, 0, 0};
        target->online = false;
        return true;
    }
    if (pending.active)
        return false;
    if (request->type == CONNECT) {
        uint16_t delta = (uint16_t)(request->session - target->attempted);
        return !target->attempted || (delta && delta <= INT16_MAX);
    }
    return target->online && request->session == target->report.session &&
           request->ticket == target->report.ticket &&
           request->velocity.sequence == target->issued + 1;
}

/* Independent input vector. These are raw counts, never the requested speed.
 * The physical endpoints use their own node_apply implementation. */
static uint16_t samples[NODE_COUNT] = {1, 1, 381, 466};

static bool route(const drive_message* input, unsigned side, uint32_t now,
                  drive_message* output, bool damaged) {
    uint8_t wire[WIRE_SIZE], body[BODY_SIZE];
    drive_message message = *input;
    if (side == LINUX_SIDE && !prepare(&message, now))
        return false;
    size_t n = drive_encode(&message, wire), size = 0;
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
    if (!drive_decode(body, size, output))
        return false;
    if (side == LINUX_SIDE) {
        if (pending.active)
            linux_nodes[pending.command.node - 1].online = false;
        pending.command = message;
        pending.sent = now;
        pending.active = true;
        peer* target = &linux_nodes[message.node - 1];
        target->issued = message.velocity.sequence;
        if (message.type == CONNECT) {
            target->attempted = message.session;
            target->online = false;
        }
    }
    return true;
}

static bool consume(const drive_message* command, const drive_message* report,
                    uint32_t now) {
    expire(now);
    if (!pending.active || command->node != pending.command.node ||
        command->type != pending.command.type ||
        !drive_matches(&pending.command, report))
        return false;
    pending.active = false;
    peer* destination = &linux_nodes[report->node - 1];
    destination->report = *report;
    destination->received = now;
    destination->online = true;
    return command->type == STOP || report->velocity.angular != TRIPPED;
}

/* Only a reply returned across the bridge can complete a transaction.
 * A rejected command supplies no acknowledgement. */
static bool deliver(const drive_message* input, uint32_t now) {
    drive_message command, report;
    if (!route(input, LINUX_SIDE, now, &command, false))
        return false;
    unsigned slot = command.node - 1;
    controller* s = &nodes[slot];
    if (!controller_accept(s, &command, now))
        return false;
    drive_message reply =
        controller_reply(s, samples[slot], command.type == STOP);
    return route(&reply, MCU_SIDE, now, &report, false) &&
           consume(input, &report, now);
}

static bool session(uint16_t id, uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message message = {node, CONNECT, id, 0, {UINT32_MAX, 0, 0}};
        if (!deliver(&message, now))
            return false;
    }
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message message = {
            node, ARM, id, linux_nodes[node - 1].report.ticket, {0, 0, 0}};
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
    bool confirmed = true;
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message stop = {.node = node, .type = STOP};
        if (!deliver(&stop, now))
            confirmed = false;
    }
    return confirmed;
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
    drive_message stale = setpoint(RIGHT), tx;
    CHECK(route(&stale, LINUX_SIDE, 5, &tx, false));
    CHECK(!route(&first, LINUX_SIDE, 5, &bad, false));
    CHECK(!route(&linux_nodes[0].report, MCU_SIDE, 5, &bad, false));
    CHECK(!route(&linux_nodes[RIGHT - 1].report, MCU_SIDE, 5, &bad, false));
    CHECK(!bridge_expire(&gateway, 4 + BRIDGE_TIMEOUT_MS));
    CHECK(bridge_expire(&gateway, 5 + BRIDGE_TIMEOUT_MS));
    CHECK(!route(&linux_nodes[RIGHT - 1].report, MCU_SIDE, 300, &bad, false));
    CHECK(gateway.timeouts == 1);
    expire(5 + LEASE_MS);
    for (unsigned i = 0; i < NODE_COUNT; ++i) {
        controller_tick(&nodes[i], 5 + LEASE_MS, false);
        CHECK(!linux_nodes[i].online && !nodes[i].demand &&
              nodes[i].timeouts == 1);
    }
    CHECK(!deliver(&stale, 606) && stop_all(607));
    CHECK(session(8, 700) && running(702) && !deliver(&stale, 703));
    CHECK(stop_all(704) && session(9, 800) && running(802));
    drive_message queued = setpoint(LEFT);
    CHECK(controller_start(&nodes[LEFT - 1], LEFT, 2UL << 16));
    CHECK(!deliver(&queued, 803) && !stop_all(804));
    CHECK(!linux_nodes[LEFT - 1].online && !nodes[LEFT - 1].demand);
    CHECK(linux_nodes[RIGHT - 1].report.type == STOPPED);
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
