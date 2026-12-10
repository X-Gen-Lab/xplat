#include "link_work.h"
#include <assert.h>

/* Scripted I/O exposes terminal and backpressure results. The same work
 * function is separately exercised by the three real domain executors. */
struct rt_port {
    rt_io input;
};
rt_io rt_read(rt_port* p, uint8_t* octet) {
    *octet = 0;
    return p->input;
}
rt_io rt_write(rt_port* p, uint8_t octet) {
    (void)p;
    (void)octet;
    return RT_WAIT;
}
void rt_gpio_write(rt_port* p, int level) {
    (void)p;
    (void)level;
}
uint32_t rt_now_ms(rt_port* p) {
    (void)p;
    return 0;
}
int main(void) {
    rt_link_work work;
    rt_port port = {RT_WAIT};
    uint8_t rx[1], tx[10];
    rt_buffer inbox = {rx, sizeof rx};
    rt_buffer outbox = {tx, sizeof tx};
    rt_buffer invalid = {NULL, 1};
    assert(!rt_link_work_init(NULL, inbox, outbox, 1));
    assert(!rt_link_work_init(&work, inbox, outbox, 0));
    assert(!rt_link_work_init(&work, invalid, outbox, 1));
    assert(rt_link_work_init(&work, inbox, outbox, 1));
    assert(rt_link_dispatch(&work, &port) == RT_WORK_WAIT_RX);
    work.session.tx_pos = 0;
    work.session.tx_left = 1;
    work.session.tx[0] = 0;
    assert(rt_link_dispatch(&work, &port) == RT_WORK_WAIT_TX);
    work.session.tx_left = 0;
    port.input = RT_END;
    assert(rt_link_dispatch(&work, &port) == RT_WORK_DONE);
    port.input = RT_FAULT;
    assert(rt_link_dispatch(&work, &port) == RT_WORK_FAILED);
    work.session.armed = 1;
    port.input = RT_LOST;
    assert(rt_link_dispatch(&work, &port) == RT_WORK_READY);
    assert(!work.session.armed);
    return 0;
}
