#include "xplat_checksum_crc16.h"

/* Four unreflected shifts of each possible high nibble under poly 0x1021. */
static const uint16_t crc16_nibbles[16] = {
    0x0000u, 0x1021u, 0x2042u, 0x3063u, 0x4084u, 0x50a5u, 0x60c6u, 0x70e7u,
    0x8108u, 0x9129u, 0xa14au, 0xb16bu, 0xc18cu, 0xd1adu, 0xe1ceu, 0xf1efu};

static uint16_t fold_nibble(uint16_t crc, unsigned int nibble) {
    unsigned int index = (crc >> 12) ^ nibble;
    return (uint16_t)(((unsigned int)crc << 4) ^ crc16_nibbles[index]);
}

int xplat_checksum_crc16_update(uint16_t* state, const uint8_t* octets,
                                size_t count) {
    size_t i;
    uint16_t crc;
    if (state == NULL || (count != 0 && octets == NULL)) {
        return 0;
    }
    crc = *state;
    for (i = 0; i < count; ++i) {
        crc = fold_nibble(crc, octets[i] >> 4);
        crc = fold_nibble(crc, octets[i] & 0x0fu);
    }
    *state = crc;
    return 1;
}
