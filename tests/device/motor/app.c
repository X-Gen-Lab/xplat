#include "xp_motor.h"

/* This board model has no G4 ADC self-calibration acknowledgement.
 * Exercise the negative initialization path only. Never command output. */
volatile unsigned rejections;
int main(void) {
    xp_motor_sample sample;
    uint16_t auxiliary = 0xbeef;
    if (!xp_motor_open()) {
        (void)xp_motor_close();
        return 1;
    }
    rejections = 1;
    if (xp_motor_read(&sample))
        rejections |= 2;
    if (xp_motor_aux(&auxiliary) && auxiliary == 0xbeef)
        rejections |= 4;
    if (xp_motor_drive(0, 0, 0))
        rejections |= 8;
    if (xp_motor_recover() && xp_motor_close())
        rejections |= 16;
    if (xp_motor_open())
        rejections |= 32;
    else
        (void)xp_motor_close();
    return rejections == 63 ? 0 : 1;
}
