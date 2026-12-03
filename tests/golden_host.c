/* Host test adapter for the frame protocol. Feed raw octets on stdin and read
 * decoder events, payload and re-encoded wire bytes on stdout. This process
 * exercises the C state machine; it has no UART or timing model. */
#include "xplat_link.h"
#include <stdio.h>

static void dump_octets(const uint8_t* octets, size_t length) {
    size_t i;
    for (i = 0; i < length; ++i) {
        printf("%02x", (unsigned int)octets[i]);
    }
}

int main(void) {
    uint8_t payload[255];
    uint8_t wire[518];
    xplat_link_rx receiver;
    size_t length = 0;
    int value;
    if (!xplat_link_init(&receiver, payload, sizeof payload)) {
        return 1;
    }
    while ((value = getchar()) != EOF) {
        xplat_link_event event =
            xplat_link_feed(&receiver, (uint8_t)value, &length);
        if (event == XPLAT_LINK_BAD_FRAME) {
            puts("BAD_FRAME");
        } else if (event == XPLAT_LINK_FRAME) {
            size_t used = xplat_link_encode(payload, length, wire, sizeof wire);
            if (!used) {
                return 1;
            }
            printf("FRAME ");
            dump_octets(payload, length);
            putchar(' ');
            dump_octets(wire, used);
            putchar('\n');
        } else if (event != XPLAT_LINK_MORE) {
            return 1;
        }
    }
    return ferror(stdin) || ferror(stdout);
}
