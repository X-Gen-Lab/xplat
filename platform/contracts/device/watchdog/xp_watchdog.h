#ifndef XPLAT_XP_WATCHDOG_H
#define XPLAT_XP_WATCHDOG_H
#include <stdint.h>
/** \file xp_watchdog.h
 * \brief Independent watchdog. A single foreground supervisor owns
 * the instance for the life of the image. Never call from an ISR.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Start once. Irreversible until reset. Reload must be 1..4095.
 * Nominal interval is (reload+1)*64 LSI cycles, subject to LSI tolerance.
 * Requires an active millisecond time base. Returns 0 on success, -1
 * for invalid input or reentry and -2 for indeterminate startup (reset
 * may follow, do not retry or assume that the watchdog is stopped).
 */
int xp_watchdog_start(uint16_t reload);
/** \brief Feed only after an application-level health check.
 * Return 0 if issued or -1 for invalid state, context or driver failure.
 */
int xp_watchdog_feed(void);
#ifdef __cplusplus
}
#endif
#endif
