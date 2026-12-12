#ifndef SAMPLE_SATURATE_H
#define SAMPLE_SATURATE_H

#include <stdint.h>

/* Return the closest representable 8-bit unsigned value. */
static inline uint8_t sample_saturate_u8(uint16_t value) {
    return value > UINT8_MAX ? UINT8_MAX : (uint8_t)value;
}

#endif
