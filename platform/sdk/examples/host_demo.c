#include "xplat_link.h"
#include <stdio.h>
#include <string.h>

int main(void)
{
    const uint8_t payload[] = {'a', 'b', 'c'};
    uint8_t wire[16];
    uint8_t received[sizeof payload];
    xplat_link_rx rx;
    size_t length;
    size_t i;
    size_t received_length = 0;
    xplat_link_event event = XPLAT_LINK_MORE;

    if (!xplat_link_init(&rx, received, sizeof received)) {
        return 1;
    }
    length = xplat_link_encode(payload, sizeof payload, wire, sizeof wire);
    for (i = 0; i < length; ++i) {
        event = xplat_link_feed(&rx, wire[i], &received_length);
    }
    if (event != XPLAT_LINK_FRAME || received_length != sizeof payload ||
        memcmp(payload, received, sizeof payload) != 0) {
        return 1;
    }
    puts("host link loopback OK (3 payload octets, CRC verified)");
    return 0;
}
