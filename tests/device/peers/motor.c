#include "xp_motor.h"

volatile unsigned steps;

static int sample(unsigned cycle, unsigned current, int trip) {
    xp_motor_sample state;
    do {
        if (xp_motor_read(&state))
            return -1;
    } while (state.cycle < cycle);
    if (state.cycle != cycle || state.current != current ||
        state.fault != (trip ? XP_MOTOR_OVERCURRENT : 0) ||
        (trip && state.duty))
        return -1;
    steps = cycle;
    return 0;
}

int main(void) {
    uint16_t auxiliary = 0;
    if (xp_motor_open() || xp_motor_aux(&auxiliary) || auxiliary != 731)
        return 1;
    for (unsigned i = 1; i <= 4; ++i)
        if (sample(i, 120, 0))
            return 2;
    if (xp_motor_drive(500, 900, 16))
        return 3;
    for (unsigned i = 5; i <= 8; ++i)
        if (sample(i, 120, 0))
            return 4;
    if (sample(9, 950, 1) || !xp_motor_recover())
        return 5;
    for (unsigned i = 10; i <= 13; ++i)
        if (sample(i, 120, 1))
            return 6;
    if (xp_motor_recover() || xp_motor_drive(450, 800, 10) || xp_motor_stop())
        return 7;
    return xp_motor_close();
}
