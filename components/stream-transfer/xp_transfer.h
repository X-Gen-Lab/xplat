#ifndef XP_TRANSFER_H
#define XP_TRANSFER_H
#include "rt_status.h"
#include <limits.h>
#include <stddef.h>
#include <stdint.h>

#if CHAR_BIT != 8 || !defined(UINT32_MAX)
#error                                                                         \
    "io.stream-transfer requires 8-bit C bytes and a 32-bit monotonic counter"
#endif

#ifdef __cplusplus
extern "C" {
#endif

/** \file xp_transfer.h
 * A single-owner, nonblocking transfer of exactly size octets. Initialize
 * each context to {0}. Call from a task or the main loop, on the same port
 * throughout an operation. The caller serializes begin, step and cancel.
 * This interface uses normal data memory on targets with separate ROM.
 */
typedef enum {
    XP_TRANSFER_IDLE = 0,
    XP_TRANSFER_READY,
    XP_TRANSFER_WAIT,
    XP_TRANSFER_DONE,
    XP_TRANSFER_TIMEOUT,
    XP_TRANSFER_CANCELLED,
    XP_TRANSFER_LOST,
    XP_TRANSFER_END,
    XP_TRANSFER_FAULT,
    XP_TRANSFER_BUSY,
    XP_TRANSFER_INVALID
} xp_transfer_result_t;

typedef struct {
    union {
        uint8_t* destination;
        const uint8_t* source;
    } buffer;
    size_t size;
    size_t count; /**< Number of accepted or received octets. */
    uint32_t start_ms, timeout_ms;
    xp_transfer_result_t state; /**< Last persistent result. */
    uint8_t writing;
} xp_transfer_t;

/** Begin receiving or sending using caller-owned storage. A span of length
 * zero completes immediately and may be NULL. READY/WAIT borrow the entire
 * span through the next terminal result or cancellation. BUSY/INVALID leave
 * an existing transfer unchanged. Reuse a terminal context for the next span.
 * Only count and state are caller-readable during a transfer.
 */
xp_transfer_result_t xp_transfer_read(xp_transfer_t* transfer,
                                      uint8_t* destination, size_t size,
                                      uint32_t start_ms, uint32_t timeout_ms);
xp_transfer_result_t xp_transfer_write(xp_transfer_t* transfer,
                                       const uint8_t* source, size_t size,
                                       uint32_t start_ms, uint32_t timeout_ms);

/** Take at most budget single-octet I/O attempts, including unsuccessful
 * attempts. Only RT_OK advances count. WAIT permits retry. LOST, END and
 * FAULT preserve the committed prefix and end the operation. A budget of
 * zero still checks the deadline. At elapsed >= timeout_ms the deadline
 * wins before the first I/O attempt. Supply modulo-2^32 monotonic snapshots
 * and observe progress within one clock revolution from start_ms.
 * A terminal step makes no port call and returns the same result.
 */
xp_transfer_result_t xp_transfer_step(xp_transfer_t* transfer, rt_port* port,
                                      uint32_t now_ms, size_t budget);

/** End the outstanding borrow before returning. Previously accepted TX bytes
 * may still be shifting on the wire. Cancellation is idempotent, and leaves
 * an existing terminal result intact.
 */
xp_transfer_result_t xp_transfer_cancel(xp_transfer_t* transfer);
#ifdef __cplusplus
}
#endif
#endif
