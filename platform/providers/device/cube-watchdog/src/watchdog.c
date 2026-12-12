#include "xp_watchdog.h"
#include "xplat_cube.h"

static IWDG_HandleTypeDef watchdog;
static enum { IDLE, STARTING, ARMED } state;

int xp_watchdog_start(uint16_t reload) {
    if (state != IDLE || reload < 1 || reload > 4095 || !xp_cube_poll_ready())
        return -1;
    watchdog.Instance = IWDG;
    watchdog.Init.Prescaler = IWDG_PRESCALER_64;
    watchdog.Init.Reload = reload;
    watchdog.Init.Window = IWDG_WINDOW_DISABLE;
    /* HAL starts counting before waiting for register synchronization. */
    state = STARTING;
    if (HAL_IWDG_Init(&watchdog) != HAL_OK)
        return -2;
    state = ARMED;
    return 0;
}

int xp_watchdog_feed(void) {
    if (state != ARMED || __get_IPSR())
        return -1;
    return HAL_IWDG_Refresh(&watchdog) == HAL_OK ? 0 : -1;
}
