#include "xplat_checksum_crc16.h"
#include "xplat_velocity.h"
#include <string.h>

int main(void) {
    const xplat_velocity_t source = {0x01020304U, -200, 300};
    const uint8_t golden[8] = {4, 3, 2, 1, 0x38, 0xff, 0x2c, 1};
    const uint8_t digits[] = "123456789";
    uint8_t wire[8] = {0};
    xplat_velocity_t decoded = {0, 0, 0};
    uint16_t crc = XPLAT_CHECKSUM_CRC16_INIT;
    if (!xplat_checksum_crc16_update(&crc, digits, 4) ||
        !xplat_checksum_crc16_update(&crc, digits + 4, 5) || crc != 0x29b1U) {
        return 1;
    }
    if (xplat_velocity_encode(&source, wire, 7) || wire[0] != 0 ||
        !xplat_velocity_encode(&source, wire, sizeof(wire)) ||
        memcmp(wire, golden, sizeof(wire)) != 0) {
        return 2;
    }
    if (xplat_velocity_decode(wire, 7, &decoded) || decoded.sequence != 0 ||
        !xplat_velocity_decode(wire, sizeof(wire), &decoded)) {
        return 3;
    }
    return decoded.sequence != source.sequence || decoded.linear != -200 ||
           decoded.angular != 300;
}
