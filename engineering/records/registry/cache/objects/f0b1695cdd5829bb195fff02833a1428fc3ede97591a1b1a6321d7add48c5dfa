#ifndef SAMPLE_SATURATE_H
#define SAMPLE_SATURATE_H

#include <stdint.h>

/* Return the closest representable 8-bit unsigned value. */
static inline uint8_t sample_saturate_u8(uint16_t value) {
    return value > UINT8_MAX ? UINT8_MAX : (uint8_t)value;
}

/* Add without wrapping when the mathematical result exceeds UINT8_MAX. */
static inline uint8_t sample_add_u8(uint8_t left, uint8_t right) {
    return sample_saturate_u8((uint16_t)left + right);
}

#endif
