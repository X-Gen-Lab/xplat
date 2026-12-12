#ifndef XPLAT_XP_RTC_H
#define XPLAT_XP_RTC_H
#include <stdint.h>
/** \file xp_rtc.h
 * \brief Read an existing 24-hour backup calendar without setting its clock.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Binary fields; years 2000..2099, month and day start at one.
 * Epoch, time zone and clock accuracy belong to the provisioning owner.
 */
typedef struct {
    uint16_t year;
    uint8_t month, day, hour, minute, second;
} xp_calendar;
/** \brief Take a coherent snapshot, single foreground owner only.
 * Nonblocking. Write the borrowed output only on success (0). Return
 * -1 for invalid context/argument, -2 for an unavailable, unsynchronized
 * or invalid calendar. The backup domain is never reset by this call.
 */
int xp_rtc_read(xp_calendar* out);
#ifdef __cplusplus
}
#endif
#endif
