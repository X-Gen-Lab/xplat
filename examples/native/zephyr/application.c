#include "xplat_link.h"
#include <posix_board_if.h>
#include <zephyr/sys/printk.h>

int main(void) {
    const uint8_t input[] = {0x7e, 3, 0x61, 0x62, 0x63, 0x82, 0xca, 0x7e};
    uint8_t payload[3];
    xplat_link_rx parser;
    size_t size = 0;
    xplat_link_event event = XPLAT_LINK_MORE;
    if (!xplat_link_init(&parser, payload, sizeof(payload))) {
        posix_exit(1);
    }
    for (size_t i = 0; i < sizeof(input); ++i) {
        event = xplat_link_feed(&parser, input[i], &size);
    }
    if (event != XPLAT_LINK_FRAME || size != 3 || payload[0] != 'a' ||
        payload[1] != 'b' || payload[2] != 'c') {
        posix_exit(1);
    }
    printk("XPlat native received abc\n");
    posix_exit(0);
}
