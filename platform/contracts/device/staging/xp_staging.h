#ifndef XPLAT_XP_STAGING_H
#define XPLAT_XP_STAGING_H
#include <stdint.h>
/** \file xp_staging.h
 * \brief Synchronous access to a dedicated inactive staging partition.
 * All addresses are byte offsets from that partition. One foreground owner,
 * no ISR calls, millisecond tick required. Never write option bytes, set a
 * boot selector, or accept arbitrary absolute addresses through this API.
 * Return 0 on success, -1 on unsupported layout, state or input, and -2 on
 * controller or verification failure. After -2, treat the image as invalid
 * and reset before retrying. Power loss can leave a partial operation.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Partition capacity in bytes, zero unless geometry is verified. */
uint32_t xp_staging_capacity(void);
/** \brief Read one aligned doubleword. Write the borrowed result only on
 * success. */
int xp_staging_read(uint32_t offset, uint64_t* value);
/** \brief Erase one 2048-byte page at an aligned offset and verify it. */
int xp_staging_erase(uint32_t offset);
/** \brief Write and verify one aligned, erased doubleword. Reject all-ones
 * data to avoid invisible changes to the Flash ECC bits.
 */
int xp_staging_program(uint32_t offset, uint64_t value);
#ifdef __cplusplus
}
#endif
#endif
