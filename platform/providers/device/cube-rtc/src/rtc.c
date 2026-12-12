#include "xp_rtc.h"
#include "xplat_cube.h"

static int valid(RTC_DateTypeDef* date, RTC_TimeTypeDef* time) {
    static const uint8_t days[] = {31, 28, 31, 30, 31, 30,
                                   31, 31, 30, 31, 30, 31};
    if (!date->Month || date->Month > 12 || date->Year > 99 ||
        time->Hours > 23 || time->Minutes > 59 || time->Seconds > 59)
        return 0;
    unsigned last = days[date->Month - 1];
    if (date->Month == 2 && date->Year % 4 == 0)
        ++last;
    return date->Date && date->Date <= last;
}

int xp_rtc_read(xp_calendar* out) {
    if (!out || __get_IPSR())
        return -1;
    if (!(RCC->BDCR & RCC_BDCR_RTCEN) || !(RCC->BDCR & RCC_BDCR_RTCSEL))
        return -2;
    __HAL_RCC_RTCAPB_CLK_ENABLE();
    const unsigned ready = RTC_ICSR_INITS | RTC_ICSR_RSF;
    if ((RTC->ICSR & (ready | RTC_ICSR_INIT)) != ready ||
        (RTC->CR & (RTC_CR_FMT | RTC_CR_BYPSHAD)))
        return -2;
    RTC_HandleTypeDef device = {0};
    device.Instance = RTC;
    RTC_TimeTypeDef time = {0};
    RTC_DateTypeDef date = {0};
    /* Reading the date unlocks the time shadow even on a failed snapshot. */
    HAL_StatusTypeDef status = HAL_RTC_GetTime(&device, &time, RTC_FORMAT_BIN);
    if (HAL_RTC_GetDate(&device, &date, RTC_FORMAT_BIN) != HAL_OK ||
        status != HAL_OK || !valid(&date, &time))
        return -2;
    *out = (xp_calendar){2000u + date.Year, date.Month,   date.Date,
                         time.Hours,        time.Minutes, time.Seconds};
    return 0;
}
