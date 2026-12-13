#include "rt_time.h"
#include "xp_power.h"
#include "xp_rtc.h"
#include "xp_watchdog.h"
#include <stddef.h>

volatile unsigned steps;

int main(void) {
    xp_calendar date = {0};
    if (xp_rtc_read(NULL) != -1 || xp_rtc_read(&date) != -2 || date.year)
        return 1;
    ++steps;
    uint32_t start = rt_now_ms(NULL);
    for (unsigned i = 0; i < 2; ++i)
        if (xp_power_idle())
            return 2;
    if (!rt_elapsed(rt_now_ms(NULL), start, 1))
        return 3;
    ++steps;
    if (!xp_watchdog_feed() || !xp_watchdog_start(0) ||
        !xp_watchdog_start(4096))
        return 4;
    ++steps;
    /* The Renode fixture has an independent watchdog at 32 kHz.
     * This test image deliberately arms it. Never deploy as an application. */
    if (xp_watchdog_start(4095) || !xp_watchdog_start(4095))
        return 5;
    ++steps;
    if (xp_watchdog_feed())
        return 6;
    ++steps;
    return 0;
}
