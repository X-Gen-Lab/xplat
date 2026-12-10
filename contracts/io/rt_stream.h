#ifndef XPLAT_RT_STREAM_H
#define XPLAT_RT_STREAM_H
#include "rt_status.h"
#include <stdint.h>

/** \file rt_stream.h
 * Synchronous single-octet stream for a task or bare-metal loop. Calls
 * perform at most one nonblocking transfer. The caller uniquely owns the
 * port. Input and output buffers may be reused immediately on return.
 */
/** \brief Read one character into octet on OK. LOST discards a corrupt
 * character. After any other result callers ignore the output value.
 */
rt_io rt_read(rt_port* port, uint8_t* octet);
/** \brief Accept one octet on OK. WAIT leaves the byte with the caller for
 * retry. Acceptance does not imply that a UART has finished shifting it.
 */
rt_io rt_write(rt_port* port, uint8_t octet);
#endif
