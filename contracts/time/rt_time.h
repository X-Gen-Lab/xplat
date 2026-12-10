#ifndef XPLAT_RT_TIME_H
#define XPLAT_RT_TIME_H
#include "rt_status.h"
#include <stdint.h>

/** \file rt_time.h
 * \brief Snapshot the task/main-loop monotonic clock modulo 2^32 milliseconds.
 * The provider supplies a coherent snapshot. The caller owns the supplied
 * port. An interval measured by subtraction must fit in one clock cycle.
 */
uint32_t rt_now_ms(rt_port* port);

/** \brief Test an interval from two snapshots, including across wrap. */
static inline int rt_elapsed(uint32_t now, uint32_t start, uint32_t interval) {
    return (uint32_t)(now - start) >= interval;
}
#endif
