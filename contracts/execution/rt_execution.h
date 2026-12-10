#ifndef XPLAT_RT_EXECUTION_H
#define XPLAT_RT_EXECUTION_H
#include "rt_status.h"
#include <stdint.h>

/** \file rt_execution.h
 * A bounded worker returns READY to run again, WAIT to select an I/O
 * direction, DONE on orderly completion or FAILED after a terminal error.
 */
typedef enum {
    RT_WORK_READY,
    RT_WORK_WAIT_RX,
    RT_WORK_WAIT_TX,
    RT_WORK_DONE,
    RT_WORK_FAILED
} rt_interest;
typedef rt_interest (*rt_work_fn)(void* context, rt_port* port);

/** \brief Enter the selected execution domain and drive one application.
 * Invoke once from main. Each callback runs in task or main-loop context,
 * outside the ISR, and borrows its port until it returns. The caller keeps
 * the callback context and all buffers alive for the domain lifetime.
 * On MCU they must survive scheduler startup. idle_ms is a positive maximum
 * idle wait before the next clock observation (milliseconds, <=32767).
 * Host returns zero on orderly input end, nonzero on initialization or
 * worker failure. The POSIX domain borrows stdin, stdout and the process-wide
 * SIGPIPE disposition exclusively for this call. It restores their previous
 * settings on return; a restoration failure also gives a nonzero result.
 * A running MCU scheduler may retain control indefinitely.
 */
int rt_execute(rt_work_fn work, void* context, uint16_t idle_ms);
#endif
