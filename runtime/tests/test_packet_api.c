#include "rt_packet.h"
#include <assert.h>
#include <string.h>

int main(void) {
    static const uint8_t empty[] = {0x7e, 0x00, 0xe1, 0xf0, 0x7e};
    uint8_t bytes[sizeof empty], saved[sizeof empty];
    rt_packet_view p = {NULL, 0};
    rt_buffer out = {bytes, sizeof bytes};
    size_t n = 23;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_OK && n == sizeof empty &&
           !memcmp(bytes, empty, n));
    memcpy(saved, bytes, n);
    out.capacity--;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_FULL && !n &&
           !memcmp(bytes, saved, sizeof bytes));
    p.size = 1;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_INVALID && !n);
    p.data = bytes;
    p.size = 256;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_INVALID && !n);
    p.size = 0;
    out.data = NULL;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_INVALID && !n);
    out.capacity = 0;
    assert(rt_packet_encode(p, out, &n) == RT_PACKET_FULL && !n);
    assert(rt_packet_encode(p, out, NULL) == RT_PACKET_INVALID);
    return 0;
}
