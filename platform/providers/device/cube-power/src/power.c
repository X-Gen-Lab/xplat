#include "xp_power.h"
#include "xplat_cube.h"

int xp_power_idle(void) {
#ifdef USE_FREERTOS
    return -1;
#else
    if (!xp_cube_poll_ready() ||
        (SCB->SCR & (SCB_SCR_SLEEPDEEP_Msk | SCB_SCR_SLEEPONEXIT_Msk)))
        return -1;
    __DSB();
    HAL_PWR_EnterSLEEPMode(PWR_MAINREGULATOR_ON, PWR_SLEEPENTRY_WFI);
    __ISB();
    return 0;
#endif
}
