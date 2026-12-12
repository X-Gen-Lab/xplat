#ifndef XPLAT_XP_CAPTURE_H
#define XPLAT_XP_CAPTURE_H
#include <stdint.h>
/** \file xp_capture.h
 * \brief One rising-edge capture input, one task or main-loop owner.
 * All operations are nonblocking and reject ISR or invalid state with -1.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Start a 1 MHz counter. Return 0 or -1 on reentry or setup error.
 * Failed setup releases timer and pin ownership.
 */
int xp_capture_open(void);
/** \brief Poll once. Returns 1 for a new timestamp, 0 when empty, -2
 * for overcapture or -1 on error. Only success writes to the borrowed
 * output. Unsigned 16-bit timestamps wrap every 65536 microseconds.
 */
int xp_capture_take(uint16_t* timestamp);
/** \brief Stop capture and release the input. Return 0 or -1. */
int xp_capture_close(void);
#ifdef __cplusplus
}
#endif
#endif
