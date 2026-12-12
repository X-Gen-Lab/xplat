#include "xplat_cube.h"

extern void __real_SystemInit(void);
extern int __real_main(void);
extern const uint32_t g_pfnVectors[];
extern void (*__preinit_array_start[])(void);
extern void (*__preinit_array_end[])(void);
extern void (*__init_array_start[])(void);
extern void (*__init_array_end[])(void);

/* The vendor routine runs before initialized RAM is available. */
void __wrap_SystemInit(void) {
    __real_SystemInit();
    SCB->VTOR = (uint32_t)(uintptr_t)g_pfnVectors;
    __DSB();
    __ISB();
}

#ifndef USE_FREERTOS
void SysTick_Handler(void) {
    HAL_IncTick();
}
#endif

/* HAL timeouts need an active, unmasked millisecond interrupt. */
int xp_cube_poll_ready(void) {
    if (__get_IPSR() || __get_PRIMASK())
        return 0;
#if !defined(__ARM_ARCH_6M__)
    if (__get_BASEPRI() || __get_FAULTMASK())
        return 0;
#endif
#ifdef USE_FREERTOS
    extern int xp_kernel_tick_paused(void);
    if (xp_kernel_tick_paused())
        return 0;
#endif
    unsigned enabled = SysTick_CTRL_ENABLE_Msk | SysTick_CTRL_TICKINT_Msk;
    return (SysTick->CTRL & enabled) == enabled;
}

static volatile int return_code;

static void stop(int status) {
    __disable_irq();
    return_code = status;
    for (;;)
        __WFI();
}

/* The selected CMSIS startup calls this hook after data and BSS. */
void __libc_init_array(void) {
    void (**entry)(void);

    SystemCoreClockUpdate();
#ifndef USE_FREERTOS
    if (HAL_Init() != HAL_OK)
        stop(-1);
#endif
    for (entry = __preinit_array_start; entry != __preinit_array_end; ++entry)
        (*entry)();
    for (entry = __init_array_start; entry != __init_array_end; ++entry)
        (*entry)();
}

void __wrap_main(void) {
    stop(__real_main());
}
