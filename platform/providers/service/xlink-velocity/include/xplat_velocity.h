#ifndef XPLAT_VELOCITY_H
#define XPLAT_VELOCITY_H

#include <stddef.h>
#include <stdint.h>

/** \brief One XLink Compact velocity-i16-v1 sample in host representation.
 * Sequence is supplied by the caller. Linear velocity is mm/s; angular
 * velocity is mrad/s. The wire format occupies eight octets.
 */
typedef struct {
    uint32_t sequence;
    int16_t linear;
    int16_t angular;
} xplat_velocity_t;

/** \brief Synchronously encode or decode one Compact record.
 * Inputs are borrowed until return and must be disjoint from writable
 * output. Returns 1 for success, 0 for invalid arguments or wrong size.
 * Failure preserves output. No allocation, shared state or deferred I/O.
 */
int xplat_velocity_encode(const xplat_velocity_t* sample, uint8_t* wire,
                          size_t capacity);
int xplat_velocity_decode(const uint8_t* wire, size_t length,
                          xplat_velocity_t* sample);

#endif
