#include <cstdio>
#include <cstring>

extern "C" {
#include "xplat_link.h"
}

// This is the same escaped frame used by the portable UART contract tests.
extern "C" void app_main(void) {
    constexpr uint8_t payload[] = {0x7d, 0x7e};
    uint8_t wire[2 * (sizeof(payload) + 3) + 2] = {};
    uint8_t decoded[sizeof(payload)] = {};
    xplat_link_rx rx;
    size_t length = 0;
    auto count = xplat_link_encode(payload, sizeof(payload), wire, sizeof(wire));
    if (count == 0 || !xplat_link_init(&rx, decoded, sizeof(decoded))) {
        return;
    }
    for (size_t i = 0; i < count; ++i) {
        auto result = xplat_link_feed(&rx, wire[i], &length);
        if (result == XPLAT_LINK_FRAME && i + 1 == count &&
            length == sizeof(payload) && !std::memcmp(decoded, payload, length)) {
            std::printf("XPLAT PASS frame=%zu payload=%zu\n", count, length);
            return;
        }
    }
}
