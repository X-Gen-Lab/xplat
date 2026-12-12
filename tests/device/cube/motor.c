#include "motor_loop.h"
#include <assert.h>
#include <limits.h>

static int cycle(motor_loop* axis, uint16_t current, int release) {
    int gate = motor_update(axis);
    motor_injected(axis, current, 0x1234, release);
    return gate;
}

static void qualify(motor_loop* axis) {
    for (unsigned n = 0; n < 4; ++n)
        assert(!cycle(axis, 8, 1));
    assert(!axis->sample.duty);
}

int main(void) {
    motor_loop left = {0}, right = {0};
    /* A duplicate injected sample is itself a timing fault. It must not
     * count toward the four subsequent qualified periods. */
    motor_loop duplicate = {0};
    qualify(&duplicate);
    motor_injected(&duplicate, 10, 0, 1);
    assert(duplicate.sample.fault == XP_MOTOR_TIMING && !duplicate.healthy);
    for (unsigned i = 0; i < 3; ++i)
        assert(!cycle(&duplicate, 10, 1) && motor_clear(&duplicate));
    assert(!cycle(&duplicate, 10, 1) && !motor_clear(&duplicate));
    left.sample.cycle = UINT32_MAX - 3;
    assert(motor_request(&left, 1000, 2000, 100));
    qualify(&left);
    assert(left.sample.cycle == 0 && left.sample.encoder == 0x1234);
    assert(!motor_request(&left, 1000, 2000, 2000));
    assert(!cycle(&left, 1, 1) && left.sample.duty == 8);
    assert(!cycle(&left, 1, 1) && left.sample.duty == 16);
    assert(cycle(&left, 1, 1) && left.sample.duty == 24);
    for (unsigned i = 0; i < 200; ++i)
        assert(cycle(&left, 1, 1));
    assert(left.sample.duty == MAX_DUTY);
    assert(cycle(&left, 1500, 1) && left.sample.duty == MAX_DUTY - 8);
    assert(cycle(&left, 2000, 1));
    assert(!left.sample.duty && left.sample.fault == XP_MOTOR_OVERCURRENT);
    assert(!right.sample.cycle && !right.sample.fault);
    for (unsigned i = 0; i < 3; ++i)
        assert(!cycle(&left, 10, 1) && motor_clear(&left));
    assert(!cycle(&left, 10, 1) && !motor_clear(&left));
    assert(!cycle(&left, 10, 1) && !left.sample.duty);
    assert(!motor_request(&left, 1000, 2000, 4));
    for (unsigned i = 0; i < 4; ++i)
        cycle(&left, 1, 1);
    assert(!cycle(&left, 1, 1) && left.sample.fault == XP_MOTOR_EXPIRED);
    qualify(&right);
    assert(!motor_request(&right, 1000, 2000, 100));
    assert(!cycle(&right, 1, 0));
    assert(right.sample.fault == XP_MOTOR_BREAK && !right.remaining);
    assert(motor_clear(&right) && motor_request(&right, 1, 2, 20));
    qualify(&right);
    assert(!motor_clear(&right) && !motor_request(&right, 1000, 2000, 5));
    assert(!motor_update(&right) && !motor_update(&right));
    assert(right.sample.fault == XP_MOTOR_TIMING && !right.remaining);
    motor_injected(&right, 1, 0, 1);
    qualify(&right);
    assert(!motor_clear(&right) && !motor_request(&right, 1000, 2000, 4));
    assert(motor_request(&right, 1001, 2001, 4) && !right.remaining);
    qualify(&right);
    assert(motor_request(&right, 1000, 1000, 4));
    qualify(&right);
    assert(motor_request(&right, 1000, 2000, 2001));
    qualify(&right);
    assert(!cycle(&right, 4096, 1));
    qualify(&right);
    assert(motor_clear(&right) && (right.sample.fault & XP_MOTOR_ADC));
    motor_inhibit(&left, XP_MOTOR_DMA);
    qualify(&left);
    assert(motor_clear(&left) && (left.sample.fault & XP_MOTOR_DMA));
    return 0;
}
