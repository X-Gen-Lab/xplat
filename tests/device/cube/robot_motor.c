/* Host policy check. The production control loop supplies all sample and
 * latch transitions, with the register layer replaced at the device API. */
#include "endpoint.h"
#include "motor_loop.h"
#include "xp_staging.h"
#include <assert.h>

static motor_loop loop;
static unsigned opens, closes;

uint32_t xp_staging_capacity(void) {
    return 0;
}
int xp_motor_open(void) {
    ++opens;
    loop = (motor_loop){0};
    return 0;
}
int xp_motor_close(void) {
    ++closes;
    return 0;
}
int xp_motor_drive(uint16_t demand, uint16_t trip, uint16_t lease) {
    return motor_request(&loop, demand, trip, lease);
}
int xp_motor_stop(void) {
    motor_inhibit(&loop, 0);
    return 0;
}
int xp_motor_read(xp_motor_sample* sample) {
    *sample = loop.sample;
    return 0;
}
int xp_motor_recover(void) {
    return motor_clear(&loop);
}

static void healthy(void) {
    for (unsigned i = 0; i < 4; ++i) {
        (void)motor_update(&loop);
        motor_injected(&loop, 64, (uint16_t)i, 1);
    }
}

int main(void) {
    uint16_t current;
    controller state = {.demand = 250, .fsm = {.state = RUNNING}};
    assert(!node_open());
    healthy();
    assert(!node_apply(&state, &current, false) && loop.remaining);
    motor_inhibit(&loop, XP_MOTOR_BREAK);
    assert(node_apply(&state, &current, false) && !loop.remaining);
    state.fsm.state = READY;
    assert(node_apply(&state, &current, true) && loop.sample.fault);
    healthy();
    assert(node_apply(&state, &current, false) && loop.sample.fault);
    assert(!node_apply(&state, &current, true) && !loop.remaining &&
           !loop.sample.fault);
    assert(!closes);
    motor_inhibit(&loop, XP_MOTOR_ADC);
    assert(node_apply(&state, &current, false) && !closes);
    assert(!node_apply(&state, &current, true));
    assert(closes == 1 && opens == 2 && !loop.remaining);
    state.fsm.state = RUNNING;
    assert(node_apply(&state, &current, false) && !loop.remaining);
    healthy();
    assert(!node_apply(&state, &current, false) && loop.remaining);
    node_disable();
    assert(!loop.remaining);
}
