#ifndef XPLAT_CRC16_H
#define XPLAT_CRC16_H

#include <stddef.h>
#include <stdint.h>

/** \file xplat_crc16.h
 * CRC-16/IBM-3740. Polynomial 0x1021, initial 0xffff, no reflection,
 * xorout zero. The check value for ASCII "123456789" is 0x29b1.
 */
#define XPLAT_CRC16_INIT 0xffffu

/** \brief Fold one wire octet into a caller-owned CRC register.
 * Eight iterations. No allocation, table, I/O, or shared mutable state.
 */
static inline uint16_t xplat_crc16_octet(uint16_t crc, uint8_t octet) {
    unsigned int bit;
    crc ^= (uint16_t)((uint16_t)octet << 8);
    for (bit = 0; bit < 8; ++bit) {
        if ((crc & 0x8000u) != 0u) {
            crc = (uint16_t)((crc << 1) ^ 0x1021u);
        } else {
            crc = (uint16_t)(crc << 1);
        }
    }
    return crc;
}

/** \brief Fold count octets into an initialized, exclusively owned state.
 * Input is borrowed during this call. NULL input is valid for count zero.
 * \return 1 on success, or 0 on invalid pointers with state unchanged.
 * The calling context supplies a linear processing budget in count.
 */
static inline int xplat_crc16_update(uint16_t* state, const uint8_t* data,
                                     size_t count) {
    size_t i;
    uint16_t crc;
    if (state == NULL || (count && data == NULL)) {
        return 0;
    }
    crc = *state;
    for (i = 0; i < count; ++i) {
        crc = xplat_crc16_octet(crc, data[i]);
    }
    *state = crc;
    return 1;
}
#endif
