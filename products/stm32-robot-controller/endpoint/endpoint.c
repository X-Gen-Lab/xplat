#include "endpoint.h"
#include "xp_periodic.h"
#include "xp_serial.h"

static struct {
    controller control;
    xplat_link_rx rx;
    uint8_t body[BODY_SIZE], tx[WIRE_SIZE];
    size_t next, count;
    unsigned initialized, failed;
} bus;
static struct {
    uint32_t serial, check;
} boot __attribute__((section(".noinit")));
volatile uint32_t node_observation;
volatile uint32_t node_heartbeat;
volatile uint32_t node_cycles;

static int work(void* unused, uint32_t now) {
    (void)unused;
    if (!bus.initialized) {
        if (xp_serial_open(9600))
            return -1;
        bus.failed = node_open() != 0;
        bus.initialized = 1;
    }
    controller* state = &bus.control;
    controller_tick(state, now, bus.failed != 0);
    uint8_t accepted = 0;
    for (unsigned i = 0; i < 8; i++) {
        uint8_t octet;
        int status = xp_serial_try_read(&octet);
        if (!status)
            break;
        if (status < 0) {
            controller_tick(state, now, true);
            xplat_link_init(&bus.rx, bus.body, sizeof bus.body);
            break;
        }
        size_t bytes = 0;
        xplat_link_event event = xplat_link_feed(&bus.rx, octet, &bytes);
        if (event == XPLAT_LINK_FRAME) {
            drive_message message;
            if (drive_decode(bus.body, bytes, &message) &&
                controller_accept(state, &message, now))
                accepted = message.type;
            break;
        }
    }
    uint16_t current = 0;
    /* Never recover in response to a duplicate, a STOP or a stale ticket.
     * Recovery is a separate disabled transition before the next ARM. */
    bool reconnect = accepted == CONNECT && state->fsm.state == READY;
    if (reconnect && bus.failed)
        bus.failed = node_open() != 0;
    /* A STOP requires fresh device confirmation, even on an idle axis.
     * A failed read cannot supply a valid observation of a latched fault. */
    bool disabled = accepted == STOP && !bus.failed && !node_disable();
    int applied = bus.failed ? -1 : node_apply(state, &current, reconnect);
    if (applied < 0) {
        (void)node_disable();
        disabled = false;
    }
    if (applied || (accepted == STOP && !disabled))
        controller_tick(state, now, true);
    if (accepted && bus.next == bus.count) {
        drive_message report = controller_reply(state, current, disabled);
        bus.count = drive_encode(&report, bus.tx);
        bus.next = 0;
    }
    if (bus.next < bus.count) {
        int status = xp_serial_try_write(bus.tx[bus.next]);
        if (status < 0) {
            node_disable();
            return -1;
        }
        if (status)
            ++bus.next;
    }
    node_observation = 256U * state->node + state->fsm.state;
    if (node_heartbeat < 3)
        ++node_heartbeat;
    ++node_cycles;
    return 0;
}

int endpoint_run(uint8_t node) {
    /* Warm reset detection only. Cold boot has no durable identity. */
    if (!boot.serial || boot.check != ~boot.serial || boot.serial >= 65535U)
        boot.serial = 1;
    else
        ++boot.serial;
    boot.check = ~boot.serial;
    if (!controller_start(&bus.control, node, boot.serial << 16) ||
        !xplat_link_init(&bus.rx, bus.body, sizeof bus.body))
        return -1;
    int result = xp_schedule(work, 0, 1);
    node_disable();
    return result;
}
