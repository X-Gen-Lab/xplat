#include "xplat_velocity.h"
#include <xlink/codec/compact.h>

static int16_t signed_field(const uint8_t* p) {
    const uint32_t n = (uint32_t)p[0] | ((uint32_t)p[1] << 8);
    return (int16_t)(n >= 0x8000U ? (int32_t)n - 65536L : (int32_t)n);
}

int xplat_velocity_encode(const xplat_velocity_t* sample, uint8_t* wire,
                          size_t capacity) {
    uint8_t payload[4];
    if (sample == NULL) {
        return 0;
    }
    payload[0] = (uint8_t)sample->linear;
    payload[1] = (uint8_t)((uint16_t)sample->linear >> 8);
    payload[2] = (uint8_t)sample->angular;
    payload[3] = (uint8_t)((uint16_t)sample->angular >> 8);
    return xlink_compact_encode(sample->sequence, payload, sizeof(payload),
                                wire, capacity) == XLINK_OK;
}

int xplat_velocity_decode(const uint8_t* wire, size_t length,
                          xplat_velocity_t* sample) {
    xlink_compact_sample_t decoded;
    if (sample == NULL ||
        xlink_compact_decode(wire, length, &decoded) != XLINK_OK) {
        return 0;
    }
    sample->sequence = decoded.sequence;
    sample->linear = signed_field(decoded.payload);
    sample->angular = signed_field(decoded.payload + 2);
    return 1;
}
