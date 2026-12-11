#include "xplat_checksum_crc16.h"
#include "xplat_crc16.h"

int xplat_checksum_crc16_update(uint16_t* state, const uint8_t* octets,
                                size_t count) {
    return xplat_crc16_update(state, octets, count);
}
