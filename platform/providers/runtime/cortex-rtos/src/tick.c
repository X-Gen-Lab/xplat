#include "xplat_cube.h"

/* The kernel is the sole owner of SysTick, including its IRQ priority.
 * Cube may pause only its own millisecond counter. */
static volatile uint32_t milliseconds;
static volatile uint32_t paused;

HAL_StatusTypeDef HAL_InitTick(uint32_t priority) {
    if (priority != (1u << __NVIC_PRIO_BITS) - 1u ||
        uwTickFreq != HAL_TICK_FREQ_1KHZ)
        return HAL_ERROR;
    uwTickPrio = priority;
    return HAL_OK;
}
int xp_kernel_tick_paused(void) {
    return paused != 0;
}

void HAL_SuspendTick(void) {
    paused = 1;
}
void HAL_ResumeTick(void) {
    paused = 0;
}
void vApplicationTickHook(void) {
    if (!paused)
        ++milliseconds;
}
uint32_t HAL_GetTick(void) {
    return milliseconds;
}
