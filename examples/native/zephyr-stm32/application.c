#include "xplat_link.h"
#include <zephyr/sys/printk.h>

int main(void) {
    const uint8_t input[] = {0x7e, 3, 'a', 'b', 'c', 0x82, 0xca, 0x7e};
    uint8_t payload[3];
    xplat_link_rx parser;
    size_t size = 0;
    xplat_link_event event = XPLAT_LINK_MORE;
    if (!xplat_link_init(&parser, payload, sizeof(payload))) {
        return 1;
    }
    for (size_t i = 0; i < sizeof(input); ++i) {
        event = xplat_link_feed(&parser, input[i], &size);
    }
    if (event != XPLAT_LINK_FRAME || size != 3 || payload[0] != 'a' ||
        payload[1] != 'b' || payload[2] != 'c') {
        printk("XPlat link rejected\n");
        return 1;
    }
    printk("XPlat STM32 received %c%c%c\n", payload[0], payload[1], payload[2]);
    return 0;
}
