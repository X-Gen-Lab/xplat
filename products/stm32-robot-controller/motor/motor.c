#include "endpoint.h"
#include "xp_motor.h"
#include "xp_staging.h"

volatile uint32_t available_staging;
static bool opened;
static bool running;

int node_open(void) {
    available_staging = xp_staging_capacity();
    if (opened || xp_motor_open())
        return -1;
    opened = true;
    return 0;
}

int node_disable(void) {
    if (!opened || xp_motor_stop())
        return -1;
    running = false;
    return 0;
}

int node_apply(const controller* s, uint16_t* current, bool reconnect) {
    xp_motor_sample sample;
    if (!opened && reconnect && s->fsm.state == READY)
        return node_open();
    if (xp_motor_read(&sample))
        return -1;
    *current = sample.current;
    if (sample.fault) {
        if (running && node_disable())
            return -1;
        if (!reconnect || s->fsm.state != READY)
            return NODE_INHIBITED;
        if (sample.fault & (XP_MOTOR_ADC | XP_MOTOR_DMA)) {
            if (xp_motor_close())
                return -1;
            opened = false;
            return node_open();
        }
        return xp_motor_recover();
    }
    if (s->fsm.state != RUNNING || !s->demand)
        return running ? node_disable() : 0;
    /* Reference calibration only. Renew a short, sample-counted lease. */
    if (xp_motor_drive(s->demand, 1024, 80)) {
        node_disable();
        return -1;
    }
    running = true;
    return 0;
}
