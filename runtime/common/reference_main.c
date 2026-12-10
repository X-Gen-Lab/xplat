#include "link_work.h"

#ifndef RT_REFERENCE_RX
#define RT_REFERENCE_RX     32
#define RT_REFERENCE_BUDGET 16
#endif

int main(void) {
    static rt_link_work service;
    static uint8_t rx[RT_REFERENCE_RX], tx[2 * (RT_REFERENCE_RX + 3) + 2];
    rt_buffer inbox = {rx, sizeof rx}, outbox = {tx, sizeof tx};
    if (!rt_link_work_init(&service, inbox, outbox, RT_REFERENCE_BUDGET))
        return 1;
    return rt_execute(rt_link_dispatch, &service, RT_IDLE_MS);
}
