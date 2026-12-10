#include "link_work.h"

/* Product owns the service, budget and buffer lifetimes across scheduler
 * startup. This file is identical for POSIX, AVR and Cortex-M4 FreeRTOS. */
static rt_link_work service;
static uint8_t rx[16], tx[40];

int main(void) {
    rt_buffer inbox = {rx, sizeof rx};
    rt_buffer outbox = {tx, sizeof tx};
    if (!rt_link_work_init(&service, inbox, outbox, 8))
        return 1;
    return rt_execute(rt_link_dispatch, &service, RT_IDLE_MS);
}
