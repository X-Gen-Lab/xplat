#ifndef XPLAT_G4_MOTOR_LOOP_H
#define XPLAT_G4_MOTOR_LOOP_H
#include "xp_motor.h"

enum { PWM_COUNTS = 800, DEAD_TICKS = 8, MAX_DUTY = 760 };

typedef struct {
    xp_motor_sample sample;
    uint16_t demand, trip, remaining;
    unsigned healthy;
    unsigned awaiting;
} motor_loop;

void motor_inhibit(volatile motor_loop* loop, unsigned fault);
int motor_request(volatile motor_loop* loop, uint16_t demand, uint16_t trip,
                  uint16_t lease);
int motor_clear(volatile motor_loop* loop);
int motor_update(volatile motor_loop* loop);
void motor_injected(volatile motor_loop* loop, uint16_t current,
                    uint16_t encoder, int released);
#endif
