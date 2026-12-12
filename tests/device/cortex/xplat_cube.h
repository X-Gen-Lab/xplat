#ifndef XPLAT_TEST_TICK_HAL_H
#define XPLAT_TEST_TICK_HAL_H
/* Tick-only HAL boundary used on generic CPU machines, never an STM32. */
#include <stdint.h>
#if defined(__ARM_ARCH_6M__)
#define __NVIC_PRIO_BITS 2
#else
#define __NVIC_PRIO_BITS 4
#endif
typedef enum { HAL_OK, HAL_ERROR } HAL_StatusTypeDef;
#define HAL_TICK_FREQ_1KHZ 1
extern uint32_t uwTickFreq, uwTickPrio;
HAL_StatusTypeDef HAL_InitTick(uint32_t priority);
int xp_kernel_tick_paused(void);
void HAL_SuspendTick(void);
void HAL_ResumeTick(void);
uint32_t HAL_GetTick(void);
#endif
