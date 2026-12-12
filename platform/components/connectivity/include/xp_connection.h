#ifndef XP_CONNECTION_H
#define XP_CONNECTION_H

#include <stdbool.h>
#include <stdint.h>

/** \file xp_connection.h
 * One owner drives one connection from task context. The driver owns its
 * socket, buffers and close operation. Deliver callbacks on the owner's queue
 * with the attempt token returned by step. Call at least once per clock wrap.
 * Time is monotonic milliseconds modulo 2^32. No allocation or waiting.
 */
typedef enum {
    XP_IDLE,
    XP_CONNECTING,
    XP_CONNECTED,
    XP_BACKOFF,
    XP_CANCELLED
} xp_phase;
enum { XP_CONNECT_TIMEOUT = -1 };
typedef struct {
    xp_phase phase;
    uint32_t token, started, timeout_ms, initial_ms, maximum_ms, delay_ms;
    uint32_t connects, failures;
    int error;
} xp_connection;

/** \brief Accept a bounded ASCII DNS host or canonical dotted IPv4 address.
 * Set ipv4_only for datagrams. No scheme, credentials, port or trailing dot.
 */
bool xp_endpoint_valid(const char* host, bool ipv4_only);

/** \brief Reject zero, inverted or >INT32_MAX durations without modifying link.
 * Reinitialization requires releasing the previous driver and draining events.
 */
bool xp_connection_init(xp_connection* link, uint32_t timeout_ms,
                        uint32_t initial_ms, uint32_t maximum_ms);
/** \brief Expire attempts and return a nonzero token once per new attempt.
 * On entering BACKOFF close the transport. Only retry when step returns a
 * token.
 */
uint32_t xp_connection_step(xp_connection* link, uint32_t now);
/** \brief Acknowledge the pending attempt before its deadline. Stale or
 * duplicate callbacks return false. A late callback expires the attempt.
 */
bool xp_connection_ready(xp_connection* link, uint32_t token, uint32_t now);
/** \brief Record failure only for the active token, with bounded retry delay.
 */
bool xp_connection_lost(xp_connection* link, uint32_t token, uint32_t now,
                        int error);
/** \brief Revoke the token permanently. The caller closes transport handles. */
void xp_connection_cancel(xp_connection* link);

#endif
