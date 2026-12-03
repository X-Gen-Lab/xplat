#include "xplat_checksum_crc16.h"

#include <stddef.h>

int main(void) {
    const uint8_t check[] = {0x31, 0x32, 0x33, 0x34, 0x35,
                             0x36, 0x37, 0x38, 0x39};
    uint8_t binary[256];
    uint16_t state;
    uint16_t other = XPLAT_CHECKSUM_CRC16_INIT;
    size_t split;

    for (split = 0; split <= sizeof(check); ++split) {
        state = XPLAT_CHECKSUM_CRC16_INIT;
        if (!xplat_checksum_crc16_update(&state, check, split) ||
            !xplat_checksum_crc16_update(&state, NULL, 0) ||
            !xplat_checksum_crc16_update(&state, check + split,
                                         sizeof(check) - split) ||
            state != 0x29b1u) {
            return 1;
        }
    }
    if (!xplat_checksum_crc16_update(&other, NULL, 0) || other != 0xffffu ||
        xplat_checksum_crc16_update(NULL, NULL, 0) ||
        xplat_checksum_crc16_update(NULL, check, sizeof(check)) ||
        xplat_checksum_crc16_update(&state, NULL, 1) || state != 0x29b1u) {
        return 2;
    }
    for (split = 0; split < sizeof(binary); ++split) {
        binary[split] = (uint8_t)split;
    }
    state = XPLAT_CHECKSUM_CRC16_INIT;
    if (!xplat_checksum_crc16_update(&state, check, 4) ||
        !xplat_checksum_crc16_update(&other, binary, sizeof(binary)) ||
        !xplat_checksum_crc16_update(&state, check + 4, sizeof(check) - 4) ||
        other != 0x3fbdu || state != 0x29b1u) {
        return 3;
    }
    return 0;
}
