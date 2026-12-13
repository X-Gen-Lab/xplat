#include "xp_periodic.h"
#include "xplat_cube.h"

#ifdef USE_FREERTOS
#error "Cooperative scheduling requires the bare-metal tick owner"
#endif

int xp_schedule(xp_periodic_fn worker, void* context, uint16_t period_ms) {
    static unsigned started;
    if (started || __get_IPSR() || __get_PRIMASK() || !worker || !period_ms ||
        period_ms > 32767 || HAL_GetTickFreq() != HAL_TICK_FREQ_1KHZ ||
        !(SysTick->CTRL & SysTick_CTRL_TICKINT_Msk))
        return -1;
    started = 1;
    uint32_t previous = HAL_GetTick();
    for (;;) {
        /* A pending tick wakes WFI even with PRIMASK set. Recheck elapsed
         * time after unmasking, including spurious wakeups and wrap. */
        __disable_irq();
        uint32_t now = HAL_GetTick();
        if (now - previous < period_ms) {
            __DSB();
            __WFI();
            __enable_irq();
            continue;
        }
        __enable_irq();
        previous += period_ms;
        if (now - previous >= period_ms || worker(context, now) ||
            HAL_GetTick() - previous >= period_ms)
            return -1;
    }
}
