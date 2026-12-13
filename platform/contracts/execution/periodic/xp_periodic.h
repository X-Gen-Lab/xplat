#ifndef XPLAT_XP_PERIODIC_H
#define XPLAT_XP_PERIODIC_H
#include <stdint.h>

/** \file xp_periodic.h
 * \brief Single periodic worker in task or main-loop context.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Return zero before the next release, or nonzero to fail stop.
 * now_ms is a modulo-2^32 monotonic snapshot. Do not block or keep
 * scheduler-owned objects. The application owns context for the lifetime
 * of the scheduler and may pass NULL when no context is needed.
 */
typedef int (*xp_periodic_fn)(void* context, uint32_t now_ms);

/** \brief Start once from main with interrupts enabled.
 * period_ms must be 1..32767. The first invocation is after one period.
 * Any return from this call is an error. A startup failure after acquiring
 * scheduler storage requires a reset. Worker failure and missed deadlines
 * stop scheduling; use independent hardware protection for actuators.
 */
int xp_schedule(xp_periodic_fn worker, void* context, uint16_t period_ms);
#ifdef __cplusplus
}
#endif
#endif
