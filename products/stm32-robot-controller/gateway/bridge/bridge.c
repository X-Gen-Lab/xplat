#include "bridge.h"

static bool reset(bridge_input* input) {
    return xplat_link_init(&input->rx, input->body, sizeof input->body);
}

bool bridge_open(robot_bridge* bridge) {
    if (!bridge)
        return false;
    *bridge = (robot_bridge){0};
    return reset(&bridge->input[LINUX_SIDE]) && reset(&bridge->input[MCU_SIDE]);
}

bool bridge_expire(robot_bridge* bridge, uint32_t now) {
    if (!bridge->waiting || now - bridge->started < BRIDGE_TIMEOUT_MS)
        return false;
    ++bridge->timeouts;
    bridge->waiting = false;
    (void)reset(&bridge->input[MCU_SIDE]);
    return true;
}

static bool matches(const drive_message* command, const drive_message* report) {
    int state = report->velocity.angular;
    if (report->type != REPORT || command->node != report->node ||
        !report->ticket || report->velocity.linear < 0 ||
        report->velocity.linear > 4095 || state < OFFLINE || state > TRIPPED)
        return false;
    /* STOP is unconditional and does not advance the endpoint ticket. */
    if (command->type == STOP)
        return state == OFFLINE || state == TRIPPED;
    if (command->session != report->session ||
        command->velocity.sequence != report->velocity.sequence)
        return false;
    uint32_t next = command->ticket + 1u;
    return command->type == CONNECT || report->ticket == (next ? next : 1u);
}

bool bridge_feed(robot_bridge* bridge, unsigned source, uint8_t byte,
                 uint32_t now, bridge_output* out) {
    if (!bridge || !out || source > MCU_SIDE)
        return false;
    (void)bridge_expire(bridge, now);
    bridge_input* input = &bridge->input[source];
    if (now - input->last >= 100)
        (void)reset(input);
    input->last = now;
    size_t size = 0;
    xplat_link_event event = xplat_link_feed(&input->rx, byte, &size);
    if (event == XPLAT_LINK_MORE)
        return false;
    if (event != XPLAT_LINK_FRAME)
        goto reject;
    /* Short, non-drive link diagnostics terminate on the service port.
     * Never echo an R/1 command or report to its sender. */
    if (source == MCU_SIDE && size <= 3 && !bridge->waiting &&
        (!size || input->body[0] != 'R')) {
        out->destination = MCU_SIDE;
        out->count = xplat_link_encode(input->body, size, out->wire, WIRE_SIZE);
        return out->count != 0;
    }
    drive_message message;
    if (!drive_decode(input->body, size, &message))
        goto reject;
    if (source == LINUX_SIDE) {
        if (message.type == REPORT ||
            (bridge->waiting && message.type != STOP) ||
            (message.type != STOP && !message.session) ||
            (message.type == CONNECT && message.ticket) ||
            ((message.type == ARM || message.type == DRIVE) && !message.ticket))
            goto reject;
        bridge->request = message;
        bridge->started = now;
        bridge->waiting = true;
        out->destination = MCU_SIDE;
    } else {
        if (!bridge->waiting || !matches(&bridge->request, &message))
            goto reject;
        bridge->waiting = false;
        out->destination = LINUX_SIDE;
    }
    out->count = drive_encode(&message, out->wire);
    return out->count != 0;
reject:
    ++bridge->rejected;
    return false;
}
