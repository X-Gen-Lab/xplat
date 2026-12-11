#ifndef XP_MCS51_ROM_H
#define XP_MCS51_ROM_H

#include <limits.h>
#include <stdint.h>

/** \file xp_mcs51_rom.h
 * Read-only octets in MCS-51 CODE space using the SDCC small-model ABI.
 * A ROM reference carries a CODE address. DATA and XDATA pointers have
 * different access instructions and are supplied by their own providers.
 */
#if !defined(__SDCC_mcs51) || !defined(__SDCC_MODEL_SMALL) || CHAR_BIT != 8
#error "memory.mcs51.rom requires an 8-bit octet and SDCC MCS-51 small model"
#endif

#define XP_ROM_STORAGE __code
typedef const __code uint8_t* xp_rom_ref_t;

/** \brief Read one octet from a caller-owned, immutable CODE span.
 * Synchronous and allocation-free. May be used from foreground or ISR.
 * The caller supplies a valid reference and an in-range byte offset.
 */
static inline uint8_t xp_rom_read_octet(xp_rom_ref_t begin, uint16_t offset) {
    return begin[offset];
}

#endif
