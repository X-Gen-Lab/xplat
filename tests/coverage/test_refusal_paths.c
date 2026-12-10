#include <assert.h>
#include <stddef.h>
#include <stdint.h>

#include "session.h"
#include "xplat_link.h"

struct rt_port {
    const uint8_t* input;
    size_t size;
    size_t offset;
    unsigned writes;
    unsigned changes;
};

uint32_t rt_now_ms(rt_port* port) {
    (void)port;
    return 0;
}

rt_io rt_read(rt_port* port, uint8_t* octet) {
    if (port->offset == port->size)
        return RT_END;
    *octet = port->input[port->offset++];
    return RT_OK;
}

rt_io rt_write(rt_port* port, uint8_t octet) {
    (void)octet;
    ++port->writes;
    return RT_OK;
}

void rt_gpio_write(rt_port* port, int active) {
    (void)active;
    ++port->changes;
}

int main(void) {
    static const uint8_t frame[] = {0x7e, 0x00, 0xe1, 0xf0, 0x7e};
    rt_port port = {frame, sizeof frame, 0, 0, 0};
    uint8_t rx[4], tx[16];
    rt_session session;
    xplat_link_rx parser;
    xplat_link_event event = XPLAT_LINK_MORE;
    size_t i, size = 0;

    assert(xplat_link_init(&parser, rx, sizeof rx));
    /* A matching high CRC octet must not hide a corrupt low octet. */
    for (i = 0; i < 3; ++i)
        assert(xplat_link_feed(&parser, frame[i], &size) == XPLAT_LINK_MORE);
    assert(xplat_link_feed(&parser, 0, &size) == XPLAT_LINK_BAD_FRAME);
    /* Inject an invalid state tag, then resynchronize on the next valid frame.
     */
    parser.state = UINT8_MAX;
    assert(xplat_link_feed(&parser, 1, &size) == XPLAT_LINK_BAD_FRAME);
    for (i = 0; i < sizeof frame; ++i)
        event = xplat_link_feed(&parser, frame[i], &size);
    assert(event == XPLAT_LINK_FRAME && size == 0);

    assert(rt_session_init(&session, rx, sizeof rx, tx, sizeof tx));
    /* Force the post-init capacity invariant to fail in the real packet
     * encoder. */
    session.tx_capacity = 0;
    assert(rt_step(&session, &port, sizeof frame) == RT_FAULT);
    assert(session.tx_left == 0 && port.writes == 0 && port.changes == 0);
    return 0;
}
