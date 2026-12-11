#ifndef XPLAT_FREERTOS_CONFIG_H
#define XPLAT_FREERTOS_CONFIG_H
#define configCPU_CLOCK_HZ                   16000000UL
#define configTICK_RATE_HZ                   1000U
#define configUSE_PREEMPTION                 1
#define INCLUDE_xTaskGetCurrentTaskHandle    1
#define INCLUDE_vTaskSuspend                 1
#define configUSE_IDLE_HOOK                  0
#define configUSE_TICK_HOOK                  0
#define configMAX_PRIORITIES                 3
#define configMINIMAL_STACK_SIZE             128
#define configMAX_TASK_NAME_LEN              8
#define configTICK_TYPE_WIDTH_IN_BITS        TICK_TYPE_WIDTH_32_BITS
#define configUSE_TIMERS                     0
#define configTIMER_TASK_STACK_DEPTH         configMINIMAL_STACK_SIZE
#define configSUPPORT_STATIC_ALLOCATION      1
#define configKERNEL_PROVIDED_STATIC_MEMORY  1
#define configSUPPORT_DYNAMIC_ALLOCATION     0
#define configKERNEL_INTERRUPT_PRIORITY      240
#define configMAX_SYSCALL_INTERRUPT_PRIORITY 80
#endif
