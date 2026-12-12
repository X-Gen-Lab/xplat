#include "xp_connection.h"
#include <stddef.h>

bool xp_connection_init(xp_connection* link, uint32_t timeout_ms,
                        uint32_t initial_ms, uint32_t maximum_ms) {
    if (link == NULL || !timeout_ms || timeout_ms > INT32_MAX || !initial_ms ||
        initial_ms > maximum_ms || maximum_ms > INT32_MAX)
        return false;
    *link = (xp_connection){.timeout_ms = timeout_ms,
                            .initial_ms = initial_ms,
                            .maximum_ms = maximum_ms};
    return true;
}

bool xp_connection_lost(xp_connection* link, uint32_t token, uint32_t now,
                        int error) {
    if (link == NULL || link->token != token ||
        (link->phase != XP_CONNECTING && link->phase != XP_CONNECTED))
        return false;
    link->phase = XP_BACKOFF;
    link->started = now;
    link->delay_ms = link->delay_ms ? link->delay_ms * 2 : link->initial_ms;
    if (link->delay_ms > link->maximum_ms)
        link->delay_ms = link->maximum_ms;
    link->error = error;
    ++link->failures;
    return true;
}

static bool expired(xp_connection* link, uint32_t now) {
    return link->phase == XP_CONNECTING &&
           now - link->started >= link->timeout_ms &&
           xp_connection_lost(link, link->token, now, XP_CONNECT_TIMEOUT);
}

uint32_t xp_connection_step(xp_connection* link, uint32_t now) {
    if (link == NULL || !link->timeout_ms || expired(link, now))
        return 0;
    if (link->phase != XP_IDLE &&
        !(link->phase == XP_BACKOFF && now - link->started >= link->delay_ms))
        return 0;
    link->phase = XP_CONNECTING;
    link->started = now;
    if (++link->token == 0)
        ++link->token;
    return link->token;
}

bool xp_connection_ready(xp_connection* link, uint32_t token, uint32_t now) {
    if (link == NULL || link->phase != XP_CONNECTING || link->token != token ||
        expired(link, now))
        return false;
    link->phase = XP_CONNECTED;
    link->delay_ms = 0;
    link->error = 0;
    ++link->connects;
    return true;
}

void xp_connection_cancel(xp_connection* link) {
    if (link)
        link->phase = XP_CANCELLED;
}
