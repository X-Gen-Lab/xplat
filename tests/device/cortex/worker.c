#include "FreeRTOS.h"
#include "queue.h"
#include "semphr.h"
#include "task.h"
#include "xp_periodic.h"
#include "xplat_cube.h"

extern uint32_t stack;
extern void SVC_Handler(void), PendSV_Handler(void), SysTick_Handler(void);
uint32_t SystemCoreClock = CLOCK_HZ;
uint32_t uwTickFreq = 1, uwTickPrio;
static uint32_t calls;

/* SYS_WRITE0 followed by SYS_EXIT_EXTENDED, with an explicit exit status. */
static void report(uint32_t result) {
    register uint32_t op __asm("r0") = 4;
    register const void* arg __asm("r1") = result ? "FAIL\n" : "SCHEDULED\n";
    __asm volatile("bkpt 0xab" : "+r"(op), "+r"(arg) : : "memory");
    uint32_t status[2] = {0x20026, result};
    op = 0x20;
    arg = status;
    __asm volatile("bkpt 0xab" : "+r"(op), "+r"(arg) : : "memory");
    for (;;) {
    }
}

static int consume(void* context, uint32_t now) {
    if (context != &calls || now != (++calls) * 10u ||
        !xp_schedule(consume, context, 1))
        report(1);
    static StaticQueue_t queue, mutex, signal;
    static uint8_t storage[4];
    QueueHandle_t mailbox = xQueueCreateStatic(1, sizeof(now), storage, &queue);
    SemaphoreHandle_t lock = xSemaphoreCreateMutexStatic(&mutex);
    SemaphoreHandle_t event = xSemaphoreCreateBinaryStatic(&signal);
    uint32_t rx = 0;
    if (!mailbox || !lock || !event || !xSemaphoreTake(lock, 0) ||
        xSemaphoreTake(lock, 0) || !xQueueSend(mailbox, &now, 0) ||
        xQueueSend(mailbox, &now, 0) || !xSemaphoreGive(lock) ||
        xSemaphoreTake(event, 0) || !xSemaphoreGive(event) ||
        !xSemaphoreTake(event, 0) || !xQueueReceive(mailbox, &rx, 0) ||
        rx != now)
        report(2);
    vSemaphoreDelete(event);
    vSemaphoreDelete(lock);
    vQueueDelete(mailbox);
    if (calls == 1 && xp_kernel_tick_paused() == 0 && HAL_GetTick() == 10)
        HAL_SuspendTick();
    else if (calls == 2 && xp_kernel_tick_paused() == 1 && HAL_GetTick() == 10)
        HAL_ResumeTick();
    else if (calls == 3 && xp_kernel_tick_paused() == 0 && HAL_GetTick() == 20)
        report(0);
    else
        report(3);
    return 0;
}

void reset(void) {
    /* QEMU's ELF loader has already placed .data and .bss at their VMAs. */
    const unsigned lowest = (1u << __NVIC_PRIO_BITS) - 1u;
    if (HAL_InitTick(0) != HAL_ERROR || HAL_InitTick(lowest) != HAL_OK ||
        uwTickPrio != lowest || !xp_schedule(NULL, NULL, 10) ||
        !xp_schedule(consume, &calls, 0) ||
        !xp_schedule(consume, &calls, 32768))
        report(4);
    (void)xp_schedule(consume, &calls, 10);
    report(5);
}
__attribute__((used, section(".vectors")))
const uintptr_t vectors[16] = {[0] = (uintptr_t)&stack,
                               [1] = (uintptr_t)reset,
                               [11] = (uintptr_t)SVC_Handler,
                               [14] = (uintptr_t)PendSV_Handler,
                               [15] = (uintptr_t)SysTick_Handler};
