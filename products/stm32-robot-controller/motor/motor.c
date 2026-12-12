#include "endpoint.h"
#include "xp_motor.h"
int node_open(void) {
    return xp_motor_open();
}
int node_apply(const controller* s, uint16_t* current) {
    xp_motor_sample sample;
    if (xp_motor_read(&sample) || sample.fault)
        return -1;
    *current = sample.current;
    if (s->fsm.state != RUNNING || !s->demand)
        return xp_motor_stop();
    /* Reference calibration only. Renew a short, sample-counted lease. */
    return xp_motor_drive(s->demand, 1024, 80);
}
void node_disable(void) {
    (void)xp_motor_stop();
}
