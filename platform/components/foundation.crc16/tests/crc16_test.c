#include "xplat_crc16.h"
#include <assert.h>

int main(void) {
    static const uint8_t sample[] = {'1', '2', '3', '4', '5',
                                     '6', '7', '8', '9'};
    uint16_t first = XPLAT_CRC16_INIT, second = XPLAT_CRC16_INIT;
    assert(xplat_crc16_update(&first, sample, 4));
    assert(xplat_crc16_update(&second, sample, 9) && second == 0x29b1u);
    assert(xplat_crc16_update(&first, sample + 4, 5) && first == second);
    assert(xplat_crc16_update(&first, NULL, 0) && first == second);
    assert(!xplat_crc16_update(&first, NULL, 1) && first == second);
    assert(!xplat_crc16_update(NULL, sample, 0));
    assert(xplat_crc16_octet(XPLAT_CRC16_INIT, 0) == 0xe1f0u);
    return 0;
}
