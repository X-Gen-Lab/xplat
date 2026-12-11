#include "nexus/algorithms/crc.h"
#include "xplat_checksum_crc16.h"

int xplat_checksum_crc16_update(uint16_t* state, const uint8_t* octets,
                                size_t count) {
    static const nx_crc_model_t model = {0x1021U, 0xffffU, 0, 16, false, false};
    uint32_t reg;
    if (state == NULL) {
        return 0;
    }
    reg = *state;
    if (nx_crc_update(&model, octets, count, &reg) != NX_SUCCESS) {
        return 0;
    }
    *state = (uint16_t)reg;
    return 1;
}
