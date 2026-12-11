#include "session.h"
#include "rt_packet.h"

int rt_session_init(rt_session* s, uint8_t* rx, size_t rx_size, uint8_t* tx,
                    size_t tx_size) {
    if (!s || !tx || rx_size > 255 || tx_size < 2 * (rx_size + 3) + 2 ||
        !xplat_link_init(&s->parser, rx, rx_size)) {
        return 0;
    }
    s->tx = tx;
    s->tx_capacity = tx_size;
    s->tx_pos = s->tx_left = 0;
    s->last_rx = 0;
    s->armed = s->level = 0;
    return 1;
}

static void reset_input(rt_session* s) {
    xplat_link_init(&s->parser, s->parser.buffer, s->parser.capacity);
    s->armed = 0;
}

rt_io rt_step(rt_session* s, rt_port* port, unsigned budget) {
    uint32_t now = rt_now_ms(port);
    if (s->armed && rt_elapsed(now, s->last_rx, RT_IDLE_MS)) {
        reset_input(s);
    }
    while (budget--) {
        rt_io status;
        uint8_t octet;
        size_t len;
        if (s->tx_left) {
            status = rt_write(port, s->tx[s->tx_pos]);
            if (status != RT_OK)
                return status;
            ++s->tx_pos;
            --s->tx_left;
            continue;
        }
        status = rt_read(port, &octet);
        if (status == RT_LOST) {
            reset_input(s);
            continue;
        }
        if (status != RT_OK)
            return status;
        s->armed = 1;
        s->last_rx = now;
        if (xplat_link_feed(&s->parser, octet, &len) == XPLAT_LINK_FRAME) {
            rt_packet_view packet = {s->parser.buffer, len};
            rt_buffer output = {s->tx, s->tx_capacity};
            s->tx_pos = 0;
            if (rt_packet_encode(packet, output, &s->tx_left) != RT_PACKET_OK)
                return RT_FAULT;
            s->level ^= 1;
            rt_gpio_write(port, s->level);
        }
    }
    return RT_OK;
}
