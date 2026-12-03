#ifndef XPLAT_CODEC_H
#define XPLAT_CODEC_H

#include <stddef.h>
#include <stdint.h>

/** \file xplat_codec.h
 * Unsigned wire integers in one, two or four octets. Each uint_least8_t
 * array element stores one octet, including on a target with wider C bytes.
 * All functions are synchronous and reentrant on distinct output storage.
 */
typedef enum { XPLAT_LITTLE_ENDIAN, XPLAT_BIG_ENDIAN } xplat_byte_order;

static inline int xplat_codec_shape(size_t available, unsigned int width,
                                    xplat_byte_order order) {
    return (width == 1 || width == 2 || width == 4) && width <= available &&
           (order == XPLAT_LITTLE_ENDIAN || order == XPLAT_BIG_ENDIAN);
}

/** \brief Encode a representable value into caller-owned wire storage.
 * Capacity and width count octets. Only the first width elements are touched.
 * \return 1 on success, 0 on invalid arguments with storage unchanged.
 */
static inline int xplat_codec_write(uint_least8_t* wire, size_t capacity,
                                    unsigned int width, xplat_byte_order order,
                                    uint_least32_t value) {
    unsigned int i;
    if (wire == NULL || !xplat_codec_shape(capacity, width, order) ||
        (value >> (8u * (width - 1u))) > 255u) {
        return 0;
    }
    for (i = 0; i < width; ++i) {
        unsigned int slot = order == XPLAT_LITTLE_ENDIAN ? i : width - 1u - i;
        wire[slot] = (uint_least8_t)(value & 255u);
        value >>= 8;
    }
    return 1;
}

/** \brief Read a wire integer from borrowed octets into caller storage.
 * At most four input elements are examined. On a wider-byte target,
 * elements exceeding 255 are rejected. No alignment or host endian
 * assumptions are made about the encoding.
 * \return 1 on success, 0 on invalid arguments with output unchanged.
 */
static inline int xplat_codec_read(const uint_least8_t* wire, size_t available,
                                   unsigned int width, xplat_byte_order order,
                                   uint_least32_t* value) {
    unsigned int i;
    uint_least32_t word = 0;
    if (wire == NULL || value == NULL ||
        !xplat_codec_shape(available, width, order)) {
        return 0;
    }
    for (i = 0; i < width; ++i) {
        unsigned int slot = order == XPLAT_BIG_ENDIAN ? i : width - 1u - i;
#if UINT_LEAST8_MAX > 255u
        if (wire[slot] > 255u) {
            return 0;
        }
#endif
        word = (word << 8) | wire[slot];
    }
    *value = word;
    return 1;
}
#endif
