/* Run the supervisor, bridge, all four endpoint workers and both production
 * control loops together. Replace only scheduling, serial I/O and registers. */
#define main scenario
#include "simulation/main.c"
#undef main
#include "motor_loop.h"
#include "xp_output.h"
#include "xp_periodic.h"
#include "xp_serial.h"
#include "xp_staging.h"
#include <assert.h>
#include <string.h>

const controller* power_reset(void);
const controller* chassis_reset(void);
const controller* left_reset(void);
const controller* right_reset(void);
static const controller* (*const reset_image[])(void) = {
    power_reset, chassis_reset, left_reset, right_reset};

typedef struct {
    const controller* state;
    xp_periodic_fn step;
    motor_loop axis;
    unsigned opened, pin, stuck, unreadable;
    uint16_t current;
    uint8_t tx[WIRE_SIZE];
    size_t written;
    int byte;
} device;

static device fleet[NODE_COUNT], *selected;
static uint32_t clock_ms;

int xp_schedule(xp_periodic_fn step, void* context, uint16_t ms) {
    assert(ms == 1 && !context);
    selected->step = step;
    return -1;
}

int xp_serial_open(uint32_t baud) {
    return baud == 9600 ? 0 : -1;
}

int xp_serial_try_read(uint8_t* dst) {
    if (selected->byte < 0)
        return 0;
    *dst = (uint8_t)selected->byte;
    selected->byte = -1;
    return 1;
}

int xp_serial_try_write(uint8_t byte) {
    assert(selected->written < WIRE_SIZE);
    selected->tx[selected->written++] = byte;
    return 1;
}

int xp_output_open(void) {
    selected->pin = 0;
    return 0;
}
int xp_output_write(unsigned level) {
    if (selected->stuck)
        return -1;
    selected->pin = level;
    return 0;
}
uint32_t xp_staging_capacity(void) {
    return 0;
}
int xp_motor_open(void) {
    selected->axis = (motor_loop){0};
    selected->opened = 1;
    return 0;
}
int xp_motor_close(void) {
    selected->opened = 0;
    return 0;
}
int xp_motor_stop(void) {
    if (selected->stuck)
        return -1;
    motor_inhibit(&selected->axis, 0);
    return 0;
}
int xp_motor_read(xp_motor_sample* out) {
    assert(selected->opened);
    if (selected->unreadable)
        return -1;
    *out = selected->axis.sample;
    return 0;
}
int xp_motor_drive(uint16_t demand, uint16_t trip, uint16_t lease) {
    return motor_request(&selected->axis, demand, trip, lease);
}
int xp_motor_recover(void) {
    return motor_clear(&selected->axis);
}

static void restart(unsigned node, uint16_t current) {
    selected = &fleet[node - 1];
    *selected = (device){.current = current};
    selected->state = reset_image[node - 1]();
    assert(selected->state->node == node &&
           selected->state->fsm.state == OFFLINE);
}

static void tick(int byte) {
    ++clock_ms;
    for (unsigned i = 0; i < NODE_COUNT; ++i) {
        selected = &fleet[i];
        if (selected->opened) {
            for (unsigned n = 0; n < 20; ++n) {
                (void)motor_update(&selected->axis);
                motor_injected(&selected->axis, selected->current, (uint16_t)n,
                               1);
            }
        }
        selected->byte = byte;
        assert(!selected->step(NULL, clock_ms));
    }
    expire(clock_ms);
    (void)bridge_expire(&gateway, clock_ms);
}

static void idle(unsigned ms) {
    while (ms--)
        tick(-1);
}

/* Broadcast the bridge command as bytes. Only one node may reply. */
static bool dispatch(const drive_message* tx, drive_message* reply) {
    uint8_t wire[WIRE_SIZE], body[BODY_SIZE];
    size_t n = drive_encode(tx, wire), size = 0;
    device* receiver = &fleet[tx->node - 1];
    assert(n);
    receiver->written = 0;
    for (size_t k = 0; k < n; ++k)
        tick(wire[k]);
    xplat_link_rx rx;
    assert(xplat_link_init(&rx, body, sizeof body));
    for (unsigned k = 0; k < WIRE_SIZE; ++k) {
        for (unsigned i = 0; i < NODE_COUNT; ++i)
            assert(&fleet[i] == receiver || !fleet[i].written);
        if (k >= receiver->written)
            return false;
        xplat_link_event ev = xplat_link_feed(&rx, receiver->tx[k], &size);
        if (ev == XPLAT_LINK_FRAME) {
            assert(drive_decode(body, size, reply));
            assert(drive_encode(reply, wire) == k + 1 &&
                   !memcmp(wire, receiver->tx, k + 1));
            receiver->written = 0;
            return true;
        }
        assert(ev == XPLAT_LINK_MORE);
        tick(-1);
    }
    return false;
}

static bool receive(const drive_message* tx, const drive_message* reply) {
    drive_message rx;
    return route(reply, MCU_SIDE, clock_ms, &rx, false) &&
           consume(tx, &rx, clock_ms);
}

static bool exchange(drive_message command) {
    drive_message tx, reply;
    return route(&command, LINUX_SIDE, clock_ms, &tx, false) &&
           dispatch(&tx, &reply) && receive(&tx, &reply);
}

static drive_message connect_node(uint8_t node, uint16_t id) {
    return (drive_message){node, CONNECT, id, 0, {UINT32_MAX, 0, 0}};
}

static drive_message arm(uint8_t node) {
    const drive_message* last = &linux_nodes[node - 1].report;
    return (drive_message){node, ARM, last->session, last->ticket, {0, 0, 0}};
}

static drive_message stop(uint8_t node) {
    return (drive_message){.node = node, .type = STOP};
}

static void run_node(uint8_t node, uint16_t id) {
    assert(exchange(connect_node(node, id)));
    assert(exchange(arm(node)));
    assert(exchange(setpoint(node)));
    assert(fleet[node - 1].state->fsm.state == RUNNING);
}

/* Original B01: an acknowledged left STOP, then the lost right reply variant.
 * Request N+1 is still in transit. The prior STOPPED must fail at both ends. */
static void stale_stop(uint8_t node, uint16_t id, bool lose) {
    device* d = &fleet[node - 1];
    peer* host = &linux_nodes[node - 1];
    drive_message request = stop(node), tx, old, fresh, rx;
    run_node(node, id);
    assert(route(&request, LINUX_SIDE, clock_ms, &tx, false));
    assert(dispatch(&tx, &old) && old.type == STOPPED && !d->axis.remaining);
    if (lose)
        idle(BRIDGE_TIMEOUT_MS);
    else
        assert(receive(&tx, &old));
    run_node(node, id + 1);
    assert(route(&request, LINUX_SIDE, clock_ms, &tx, false));
    assert(!route(&old, MCU_SIDE, clock_ms, &rx, false));
    assert(!consume(&tx, &old, clock_ms));
    assert(!host->online && gateway.waiting && pending.active);
    assert(d->state->fsm.state == RUNNING &&
           d->state->demand == (node == LEFT ? 175 : 225));
    assert(d->axis.remaining && d->axis.sample.duty > DEAD_TICKS);
    assert(dispatch(&tx, &fresh) && fresh.type == STOPPED);
    assert(!d->axis.remaining && !d->axis.sample.duty && !d->state->demand);
    drive_message wrong = fresh;
    wrong.type = REPORT;
    assert(!receive(&tx, &wrong) && !consume(&tx, &wrong, clock_ms));
    wrong = fresh;
    wrong.ticket++;
    assert(!receive(&tx, &wrong) && !consume(&tx, &wrong, clock_ms));
    wrong = fresh;
    wrong.velocity.sequence--;
    assert(!receive(&tx, &wrong) && !consume(&tx, &wrong, clock_ms));
    assert(receive(&tx, &fresh) && host->online);
    assert(!consume(&tx, &fresh, clock_ms) && !dispatch(&tx, &old));
    printf("node=%u old_session=%u current=%u stale_ack=0 confirmed=1 duty=0\n",
           node, id, host->report.session);
}

static void retry_stop(void) {
    device* d = &fleet[POWER - 1];
    peer* host = &linux_nodes[POWER - 1];
    drive_message first, second, reply, request = stop(POWER);
    run_node(POWER, 50);
    drive_message motion = setpoint(POWER);
    assert(exchange(motion) && !dispatch(&motion, &reply));
    assert(d->pin && d->state->fsm.state == RUNNING);
    /* Dropped request. Retry with a new serial under the same ticket. */
    assert(route(&request, LINUX_SIDE, clock_ms, &first, false));
    idle(BRIDGE_TIMEOUT_MS);
    assert(!host->online && !pending.active && d->pin);
    assert(route(&request, LINUX_SIDE, clock_ms, &second, false));
    assert(first.ticket == second.ticket &&
           first.velocity.sequence != second.velocity.sequence);
    assert(dispatch(&second, &reply) && receive(&second, &reply));
    assert(!dispatch(&first, &reply) && !d->pin);

    /* Lost reply. The node advanced its ticket already. The old response
     * cannot confirm the retry, and no pending state survives expiry. */
    run_node(POWER, 51);
    assert(route(&request, LINUX_SIDE, clock_ms, &first, false));
    assert(dispatch(&first, &reply) && !d->pin);
    idle(BRIDGE_TIMEOUT_MS);
    assert(route(&request, LINUX_SIDE, clock_ms, &second, false));
    assert(!receive(&second, &reply) && !consume(&second, &reply, clock_ms));
    assert(!dispatch(&second, &reply) && !host->online);
    idle(BRIDGE_TIMEOUT_MS);
    assert(!consume(&first, &reply, clock_ms) && !pending.active);
    assert(!exchange(connect_node(POWER, 51)));
    run_node(POWER, 52);
    assert(!dispatch(&motion, &reply) && d->pin);
    assert(exchange(stop(POWER)) && !d->pin);
    puts("retry_lost_request=confirmed retry_lost_reply=unknown reconnect=52");
}

static void wrap_and_reorder(void) {
    controller node;
    assert(controller_start(&node, LEFT, UINT32_MAX - 1));
    drive_message command = {
        LEFT, CONNECT, UINT16_MAX, 0, {UINT32_MAX - 1, 0, 0}};
    assert(controller_accept(&node, &command, UINT32_MAX - 2));
    assert(node.ticket == UINT32_MAX);
    command.type = ARM;
    command.ticket = node.ticket;
    command.velocity.sequence++;
    assert(controller_accept(&node, &command, UINT32_MAX - 1));
    drive_message report = controller_status(&node, 0);
    assert(report.ticket == 1 && drive_matches(&command, &report));
    command.type = DRIVE;
    command.ticket = node.ticket;
    command.velocity = (xplat_velocity_t){0, 200, 100};
    assert(controller_accept(&node, &command, 0));
    command.ticket = node.ticket;
    command.velocity.sequence = UINT32_MAX;
    assert(!controller_accept(&node, &command, 1));
    command.velocity.sequence = 1UL << 31;
    assert(!controller_accept(&node, &command, 2));
    assert(node.ticket == 2 && node.demand == 175 && !node.sequence);
    drive_message reconnect = connect_node(LEFT, 1);
    assert(controller_accept(&node, &reconnect, 3) && !node.demand);
    assert(!controller_accept(&node, &reconnect, 4));
    reconnect.session = UINT16_MAX;
    assert(!controller_accept(&node, &reconnect, 5));
    reconnect.session = 1 + (1U << 15);
    assert(!controller_accept(&node, &reconnect, 6));
    assert(node.session == 1 && node.fsm.state == READY);
    puts("wrap=session,sequence,ticket,time out_of_order=rejected");
}

int main(void) {
    wrap_and_reorder();
    assert(!scenario());
    memset(linux_nodes, 0, sizeof linux_nodes);
    assert(bridge_open(&gateway));
    clock_ms = UINT32_MAX - 30;
    for (uint8_t node = POWER; node <= RIGHT; ++node)
        restart(node, node == LEFT ? 37 : 53);
    idle(2);
    for (uint8_t node = POWER; node <= RIGHT; ++node)
        run_node(node, 7);
    device *left = &fleet[LEFT - 1], *right = &fleet[RIGHT - 1];
    assert(fleet[POWER - 1].pin && fleet[CHASSIS - 1].pin);
    assert(left->axis.demand == 175 && right->axis.demand == 225);
    assert(left->axis.sample.duty > DEAD_TICKS &&
           right->axis.sample.duty > DEAD_TICKS);
    assert(linux_nodes[LEFT - 1].report.velocity.linear == 37);
    assert(linux_nodes[RIGHT - 1].report.velocity.linear == 53);
    printf("outputs=1,1 current=37,53 demand=175,225 duty=%u,%u\n",
           left->axis.sample.duty, right->axis.sample.duty);

    /* A failed output write cannot prove disable, even with the right IDs. */
    fleet[CHASSIS - 1].stuck = 1;
    assert(!exchange(stop(CHASSIS)) && !linux_nodes[CHASSIS - 1].online);
    assert(fleet[CHASSIS - 1].pin && gateway.waiting);
    fleet[CHASSIS - 1].stuck = 0;
    idle(LEASE_MS);
    assert(!fleet[POWER - 1].pin && !fleet[CHASSIS - 1].pin);
    assert(!left->axis.remaining && !right->axis.remaining);
    assert(!pending.active && !gateway.waiting);
    stale_stop(LEFT, 20, false);
    stale_stop(RIGHT, 31, true);
    retry_stop();

    /* A cached idle state cannot confirm a new STOP when the device
     * rejects the disable or when there is no current observation. */
    assert(exchange(connect_node(RIGHT, 33)));
    right->stuck = 1;
    assert(!exchange(stop(RIGHT)) && !linux_nodes[RIGHT - 1].online);
    right->stuck = 0;
    idle(BRIDGE_TIMEOUT_MS);
    assert(exchange(connect_node(RIGHT, 34)));
    right->unreadable = 1;
    assert(!exchange(stop(RIGHT)) && !linux_nodes[RIGHT - 1].online);
    right->unreadable = 0;
    idle(BRIDGE_TIMEOUT_MS);
    puts("idle_stop_failed_disable=unknown failed_read=unknown");

    /* A first drive above trip after reset latches. Neither a timeout nor
     * an explicit reconnect with sustained overcurrent may clear the fault. */
    drive_message stale = setpoint(LEFT);
    restart(LEFT, 1200);
    drive_message ignored;
    assert(!dispatch(&stale, &ignored) && !left->axis.remaining);
    assert(exchange(connect_node(LEFT, 40)));
    assert(linux_nodes[LEFT - 1].report.ticket == (2U << 16) + 1);
    assert(exchange(arm(LEFT)) && !exchange(setpoint(LEFT)));
    assert(left->axis.sample.fault == XP_MOTOR_OVERCURRENT &&
           left->axis.trip == 1024);
    idle(LEASE_MS);
    assert(!exchange(connect_node(LEFT, 41)) && !left->axis.remaining);
    assert(left->state->fsm.state == TRIPPED && !left->axis.healthy);
    assert(exchange(stop(LEFT)) &&
           left->axis.sample.fault == XP_MOTOR_OVERCURRENT);
    left->current = 37;
    idle(2);
    assert(left->axis.healthy == 4 && left->axis.sample.fault &&
           !left->axis.remaining);
    assert(exchange(connect_node(LEFT, 42)) && !left->axis.sample.fault &&
           !left->axis.remaining);
    assert(exchange(arm(LEFT)) && !left->axis.remaining);
    assert(exchange(setpoint(LEFT)) && left->axis.sample.duty > DEAD_TICKS);
    left->current = 1024;
    idle(2);
    assert(left->axis.sample.fault == XP_MOTOR_OVERCURRENT &&
           !left->axis.remaining);
    assert(left->state->fsm.state == TRIPPED && !left->axis.sample.duty);
    printf("restart=2 high=1200 trip=1024 clear_high=0 recovery=42 retrip=1\n");
    return 0;
}
