#include "motor_loop.h"

void motor_inhibit(volatile motor_loop* loop, unsigned fault) {
    loop->sample.fault |= fault;
    loop->remaining = 0;
    loop->sample.duty = 0;
    loop->healthy = 0;
}

int motor_request(volatile motor_loop* loop, uint16_t demand, uint16_t trip,
                  uint16_t lease) {
    if (!demand || demand >= trip || trip > 4095 || !lease || lease > 2000 ||
        loop->sample.fault || loop->healthy < 4 ||
        (loop->remaining && loop->trip != trip)) {
        motor_inhibit(loop, 0);
        return -1;
    }
    /* Latch the accepted limit even when the very first request trips.
     * Faulted requests above cannot replace it with a more permissive one. */
    loop->trip = trip;
    if (loop->sample.current >= trip) {
        motor_inhibit(loop, XP_MOTOR_OVERCURRENT);
        return -1;
    }
    loop->demand = demand;
    /* The lease covers complete periods starting at the next update. */
    loop->remaining = lease + 1u;
    return 0;
}

int motor_clear(volatile motor_loop* loop) {
    if (!loop->sample.fault || loop->healthy < 4 || loop->remaining ||
        loop->sample.duty ||
        ((loop->sample.fault & XP_MOTOR_OVERCURRENT) && !loop->trip) ||
        (loop->sample.fault & (XP_MOTOR_DMA | XP_MOTOR_ADC)) ||
        (loop->trip && loop->sample.current >= loop->trip))
        return -1;
    loop->sample.fault = 0;
    return 0;
}

int motor_update(volatile motor_loop* loop) {
    if (loop->awaiting)
        motor_inhibit(loop, XP_MOTOR_TIMING);
    loop->awaiting = 1;
    if (!loop->remaining)
        return 0;
    if (!--loop->remaining) {
        motor_inhibit(loop, XP_MOTOR_EXPIRED);
        return 0;
    }
    return loop->sample.duty > DEAD_TICKS;
}

void motor_injected(volatile motor_loop* loop, uint16_t current,
                    uint16_t encoder, int released) {
    volatile xp_motor_sample* sample = &loop->sample;
    sample->cycle++;
    sample->current = current;
    sample->encoder = encoder;
    int expected = loop->awaiting != 0;
    if (!expected)
        motor_inhibit(loop, XP_MOTOR_TIMING);
    loop->awaiting = 0;
    if (!released)
        motor_inhibit(loop, XP_MOTOR_BREAK);
    else if (current > 4095)
        motor_inhibit(loop, XP_MOTOR_ADC);
    else if ((loop->remaining || loop->sample.fault) && loop->trip &&
             current >= loop->trip)
        motor_inhibit(loop, XP_MOTOR_OVERCURRENT);
    else {
        if (!expected)
            return;
        if (loop->healthy < 4)
            loop->healthy++;
        if (!loop->remaining)
            return;
        /* Bounded integral regulation in raw ADC counts. Clamp both
         * windup and output slew, leaving headroom for dead time. */
        int error = (int)loop->demand - (int)current;
        int delta = error / 16;
        if (delta > 8)
            delta = 8;
        if (delta < -8)
            delta = -8;
        int next = sample->duty + delta;
        if (next > MAX_DUTY)
            next = MAX_DUTY;
        sample->duty = next > 0 ? (uint16_t)next : 0;
    }
}
