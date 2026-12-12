#include "drive.h"
#include "gateway.h"
#include <stdio.h>

#define CHECK(condition)                                                       \
    do {                                                                       \
        if (!(condition)) {                                                    \
            fprintf(stderr, "failed at %d\n", __LINE__);                       \
            return 1;                                                          \
        }                                                                      \
    } while (0)

static controller nodes[NODE_COUNT];
static robot_gateway gateway;

/* Deliver complete frames through the same codecs and transition functions
 * used by the endpoints, including their identity and sequence checks. */
static bool transit(const drive_message* input, drive_message* out,
                    bool damaged) {
    uint8_t wire[WIRE_SIZE], payload[BODY_SIZE];
    xplat_link_rx rx;
    size_t n = drive_encode(input, wire), size = 0;
    if (!n || !xplat_link_init(&rx, payload, sizeof payload))
        return false;
    if (damaged)
        wire[3] ^= 1;
    for (size_t k = 0; k < n; k++) {
        xplat_link_event event = xplat_link_feed(&rx, wire[k], &size);
        if (event != (k + 1 == n ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE))
            return false;
    }
    return drive_decode(payload, size, out);
}

static bool deliver(const drive_message* input, uint32_t now) {
    drive_message request, feedback;
    if (!transit(input, &request, false))
        return false;
    controller* s = &nodes[request.node - 1];
    if (!controller_accept(s, &request, now))
        return false;
    drive_message status = controller_status(s, s->demand);
    return transit(&status, &feedback, false) && feedback.type == REPORT &&
           feedback.node == request.node && feedback.ticket == s->ticket &&
           feedback.velocity.angular == s->fsm.state;
}

static bool session(uint16_t id, uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message message = {node, CONNECT, id, 0, {UINT32_MAX, 0, 0}};
        if (!deliver(&message, now))
            return false;
        message.type = ARM;
        message.velocity.sequence = 0;
        message.ticket = nodes[node - 1].ticket;
        if (!deliver(&message, now + 1))
            return false;
    }
    return true;
}

static drive_message setpoint(uint8_t node) {
    controller* s = &nodes[node - 1];
    return (drive_message){
        node, DRIVE, s->session, s->ticket, {s->sequence + 1, 200, 100}};
}

/* The supervisor owns interlocks. A single fault stops the chassis and
 * both wheels without erasing the latching node's own diagnostic state. */
static bool supervise(uint32_t now) {
    for (unsigned i = 0; i < NODE_COUNT; i++)
        controller_tick(&nodes[i], now, false);
    for (unsigned i = 0; i < NODE_COUNT; i++) {
        drive_message feedback = controller_status(&nodes[i], nodes[i].demand),
                      report;
        if (!transit(&feedback, &report, false))
            return false;
        if (report.velocity.angular == TRIPPED ||
            report.velocity.angular == OFFLINE) {
            for (uint8_t node = POWER; node <= RIGHT; node++) {
                drive_message stop = {.node = node, .type = STOP};
                if (!deliver(&stop, now))
                    return false;
            }
            return true;
        }
    }
    return false;
}

static bool running(uint32_t now) {
    for (uint8_t node = POWER; node <= RIGHT; node++) {
        drive_message motion = setpoint(node);
        if (!deliver(&motion, now))
            return false;
    }
    return nodes[LEFT - 1].demand == 175 && nodes[RIGHT - 1].demand == 225;
}

static bool publish(uint16_t boot_id, uint32_t seq, uint32_t now) {
    robot_sample sample = {
        ROBOT_CHASSIS,
        (uint8_t)(nodes[CHASSIS - 1].fsm.state == RUNNING ? 0 : ROBOT_FAULT),
        boot_id, seq, nodes[CHASSIS - 1].demand};
    uint8_t frame[ROBOT_MAX_WIRE], body[ROBOT_PAYLOAD];
    xplat_link_rx receiver;
    size_t n = robot_frame(sample, frame, sizeof frame), length = 0;
    if (!n || !xplat_link_init(&receiver, body, sizeof body))
        return false;
    for (size_t i = 0; i < n; i++) {
        xplat_link_event e = xplat_link_feed(&receiver, frame[i], &length);
        if (e != (i + 1 == n ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE))
            return false;
    }
    return robot_receive(&gateway, body, length, now) == ROBOT_ACCEPT;
}

int main(void) {
    CHECK(robot_gateway_init(&gateway, (robot_config){LEASE_MS, 8883}));
    for (uint8_t node = POWER; node <= RIGHT; node++)
        CHECK(controller_start(&nodes[node - 1], node, 1UL << 16));
    CHECK(session(7, UINT32_MAX - 5) && running(1));
    CHECK(publish(1, 1, 1) && !publish(1, 1, 2));
    drive_message first = setpoint(LEFT), bad;
    CHECK(!transit(&first, &bad, true));
    CHECK(!controller_accept(&nodes[RIGHT - 1], &first, 2));
    CHECK(deliver(&first, 3) && !deliver(&first, 4));
    drive_message stale = setpoint(RIGHT);
    CHECK(!deliver(&stale, 1 + LEASE_MS));
    CHECK(nodes[RIGHT - 1].timeouts == 1 && supervise(1 + LEASE_MS));
    CHECK(robot_expire(&gateway, 1 + LEASE_MS) == 2);
    CHECK(session(8, 700) && running(702) && !deliver(&stale, 703));
    drive_message queued = setpoint(LEFT);
    CHECK(controller_start(&nodes[LEFT - 1], LEFT, 2UL << 16));
    CHECK(!deliver(&queued, 704) && supervise(705));
    CHECK(session(9, 800) && running(802));
    controller_tick(&nodes[LEFT - 1], 803, true);
    CHECK(supervise(804) && nodes[LEFT - 1].fsm.state == TRIPPED);
    for (unsigned i = 0; i < NODE_COUNT; i++)
        CHECK(!nodes[i].demand);
    CHECK(publish(1, 2, 805) && gateway.nodes[1].sample.flags == ROBOT_FAULT);
    CHECK(session(10, 900) && running(902) && publish(2, 0, 902));
    CHECK(gateway.nodes[1].restarts == 1 && !gateway.nodes[1].sample.flags);
    drive_message invalid = setpoint(RIGHT);
    invalid.velocity.linear = -1;
    CHECK(!deliver(&invalid, 903) && supervise(904));
    CHECK(session(11, 1000) && running(1002));
    printf("nodes=4 gateway_online=%u restarts=%lu left=%u right=%u\n",
           gateway.nodes[1].online ? 1U : 0U,
           (unsigned long)gateway.nodes[1].restarts,
           (unsigned)nodes[LEFT - 1].demand, (unsigned)nodes[RIGHT - 1].demand);
    return 0;
}
