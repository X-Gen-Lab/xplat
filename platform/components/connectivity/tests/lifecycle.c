#include "xp_connection.h"
#include <assert.h>
#include <stdio.h>

/* Drive many reconnects without yielding the same owner or resetting the
 * synthetic monotonic clock. The host test covers only policy and counters. */
static void repeated_sessions(void) {
    xp_connection link = {0};
    uint32_t now = UINT32_MAX - 100;
    for (unsigned session = 0; session < 12; ++session) {
        assert(xp_connection_init(&link, 200, 4, 32));
        assert(!link.failures && !link.connects && !link.token);
        for (unsigned i = 0; i < 10000; ++i) {
            uint32_t token = xp_connection_step(&link, now);
            assert(token && !xp_connection_ready(&link, token - 1, now));
            assert(xp_connection_ready(&link, token, now + 1));
            assert(xp_connection_lost(&link, token, now + 2, 23));
            assert(!xp_connection_step(&link, now + 5));
            assert(link.delay_ms == 4 && link.error == 23);
            now += 6;
        }
        assert(link.connects == 10000 && link.failures == 10000);
        xp_connection_cancel(&link);
        assert(!xp_connection_step(&link, now));
    }
    puts("12 host sessions, 120000 connect / loss / retry cycles passed");
}

int main(void) {
    repeated_sessions();
    assert(!xp_endpoint_valid(NULL, false));
    assert(xp_endpoint_valid("localHost", false));
    assert(xp_endpoint_valid("a-b.c2", false));
    assert(!xp_endpoint_valid("a-b.c2", true));
    assert(xp_endpoint_valid("10.0.2.2", true));
    assert(xp_endpoint_valid("255.255.255.255", false));
    const char* invalid[] = {"",
                             "a.",
                             "-a",
                             "a..b",
                             "a.b-",
                             "a b",
                             "a/b",
                             "u@host",
                             "tcp://a",
                             "h:8",
                             "256.1.0.1",
                             "01.2.3.4",
                             "1.2.3",
                             "0x7f.0.0.1.",
                             "12.13.14.15.16",
                             "0123456789012345678901234567890123456789012345678"
                             "901234567890123.test"};
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i)
        assert(!xp_endpoint_valid(invalid[i], false));
    xp_connection link;
    const uint32_t base = UINT32_MAX - 10;
    uint32_t first, second;
    assert(!xp_connection_init(NULL, 1, 10, 1));
    assert(!xp_connection_init(&link, 0, 10, 10));
    assert(!xp_connection_init(&link, 1, 100, 2));
    assert(!xp_connection_init(&link, UINT32_MAX, 10, 20));
    assert(xp_connection_init(&link, 20, 5, 9));
    first = xp_connection_step(&link, base);
    assert(first && link.phase == XP_CONNECTING);
    assert(!xp_connection_step(&link, 8));
    assert(!xp_connection_step(&link, 9));
    assert(link.phase == XP_BACKOFF && link.failures == 1 &&
           link.error == XP_CONNECT_TIMEOUT);
    assert(!xp_connection_ready(&link, first, 10));
    assert(!xp_connection_step(&link, 13));
    second = xp_connection_step(&link, 14);
    assert(second && second != first);
    assert(!xp_connection_ready(&link, first, 14));
    assert(!xp_connection_lost(&link, first, 15, 43));
    assert(xp_connection_lost(&link, second, 15, 43));
    assert(link.phase == XP_BACKOFF && link.error == 43 && link.failures == 2);
    assert(!xp_connection_step(&link, 23));
    second = xp_connection_step(&link, 24);
    assert(!xp_connection_ready(&link, second, 44));
    assert(link.phase == XP_BACKOFF);
    second = xp_connection_step(&link, 53);
    assert(xp_connection_ready(&link, second, 54));
    assert(!xp_connection_ready(&link, second, 54));
    assert(link.phase == XP_CONNECTED && link.error == 0 && link.connects == 1);
    assert(xp_connection_lost(&link, second, 55, 12));
    assert(!xp_connection_step(&link, 59));
    second = xp_connection_step(&link, 60);
    assert(second);
    xp_connection_cancel(&link);
    assert(!xp_connection_step(&link, 5000));
    assert(link.phase == XP_CANCELLED);
    assert(!xp_connection_ready(&link, second, 5000));
    assert(!xp_connection_lost(&link, second, 5000, 1));
    puts("bounded reconnect / wrap / stale events / late completion / "
         "cancellation passed");
    return 0;
}
