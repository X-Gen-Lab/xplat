#ifndef XPLAT_CORTEX_FREERTOS_CONFIG_H
#define XPLAT_CORTEX_FREERTOS_CONFIG_H
#include <stdint.h>

extern uint32_t SystemCoreClock;
void xp_kernel_fault(void) __attribute__((noreturn));

#define configASSERT(condition)                                                \
    do {                                                                       \
        if (!(condition))                                                      \
            xp_kernel_fault();                                                 \
    } while (0)
#define configCPU_CLOCK_HZ                  SystemCoreClock
#define configTICK_RATE_HZ                  1000U
#define configTICK_TYPE_WIDTH_IN_BITS       TICK_TYPE_WIDTH_32_BITS
#define configMAX_PRIORITIES                3
#define configMINIMAL_STACK_SIZE            128
#define configMAX_TASK_NAME_LEN             12
#define configUSE_PREEMPTION                1
#define configUSE_IDLE_HOOK                 0
#define configUSE_TICK_HOOK                 1
#define configUSE_MUTEXES                   1
#define configUSE_TASK_NOTIFICATIONS        1
#define configUSE_TIMERS                    1
#define configTIMER_TASK_PRIORITY           2
#define configTIMER_TASK_STACK_DEPTH        256
#define configTIMER_QUEUE_LENGTH            4
#define configSUPPORT_STATIC_ALLOCATION     1
#define configKERNEL_PROVIDED_STATIC_MEMORY 1
#define configSUPPORT_DYNAMIC_ALLOCATION    0
#define configCHECK_FOR_STACK_OVERFLOW      2
#define configENABLE_MPU                    0
#define configENABLE_TRUSTZONE              0
#define configENABLE_MVE                    0
#if defined(__ARM_FP) && __ARM_FP
#define configENABLE_FPU 1
#else
#define configENABLE_FPU 0
#endif

/* v6-M uses PRIMASK, whereas the reviewed mainline ports use four
 * priority bits and reserve logical 0..4 for non-kernel interrupts. */
#if defined(__ARM_ARCH_6M__)
#define configKERNEL_INTERRUPT_PRIORITY 192
#else
#define configKERNEL_INTERRUPT_PRIORITY      240
#define configMAX_SYSCALL_INTERRUPT_PRIORITY 80
#endif
#if defined(__ARM_ARCH_7M__) || defined(__ARM_ARCH_7EM__)
#define xPortSysTickHandler SysTick_Handler
#define xPortPendSVHandler  PendSV_Handler
#define vPortSVCHandler     SVC_Handler
#endif
#endif
