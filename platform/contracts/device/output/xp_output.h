#ifndef XPLAT_XP_OUTPUT_H
#define XPLAT_XP_OUTPUT_H

/** \file xp_output.h
 * \brief A single static push-pull output, owned by one application context.
 *
 * Nonblocking, synchronous operations. Call from main or a single task,
 * never from an ISR. The provider holds no application memory. Return zero
 * on success or -1 for an invalid state or argument, leaving hardware
 * unchanged on rejection. Logical low/high describe the physical pin.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Claim the output and drive low. A second open is rejected. */
int xp_output_open(void);
/** \brief Set an open pin to zero or one. Repeating a level is permitted. */
int xp_output_write(unsigned level);
/** \brief Drive low, then release the pin. Requires an open output. */
int xp_output_close(void);
#ifdef __cplusplus
}
#endif
#endif
