#include "FreeRTOS.h"
#include "task.h"
#include "timers.h"
#include "xp_periodic.h"

/* Static storage belongs to the one domain. A partial kernel start cannot
 * safely recycle task storage without resetting the scheduler. */
static struct {
    StaticTask_t task;
    StaticTimer_t timer;
    StackType_t stack[384];
    TaskHandle_t handle;
    xp_periodic_fn worker;
    void* context;
    TickType_t period;
} job;

/* Standalone scheduler ports can also run without the Cube entry point. */
extern void xp_app_kernel_fault(void) __attribute__((weak));

void xp_kernel_fault(void) {
    /* Halt application work and let a product watchdog expire. A separate
     * hardware break circuit is required where a latched PWM is hazardous. */
    __asm volatile("cpsid i" ::: "memory");
    if (xp_app_kernel_fault)
        xp_app_kernel_fault();
    for (;;)
        __asm volatile("wfi");
}

void vApplicationStackOverflowHook(TaskHandle_t task, char* name) {
    (void)task;
    (void)name;
    xp_kernel_fault();
}

static void release_worker(TimerHandle_t timer) {
    (void)timer;
    xTaskNotifyGive(job.handle);
}

static void run(void* unused) {
    (void)unused;
    for (;;) {
        if (ulTaskNotifyTake(pdTRUE, job.period * 2u) != 1)
            xp_kernel_fault();
        TickType_t now = xTaskGetTickCount();
        if (job.worker(job.context, now) ||
            xTaskGetTickCount() - now >= job.period)
            xp_kernel_fault();
    }
}

int xp_schedule(xp_periodic_fn worker, void* context, uint16_t period_ms) {
    uint32_t ipsr, mask;
    __asm volatile("mrs %0, ipsr" : "=r"(ipsr));
    __asm volatile("mrs %0, primask" : "=r"(mask));
    if (ipsr || mask || job.worker || !worker || !period_ms ||
        period_ms > 32767 || SystemCoreClock < 1000 || SystemCoreClock % 1000 ||
        SystemCoreClock / 1000u > (1UL << 24))
        return -1;
    job.worker = worker;
    job.context = context;
    job.period = period_ms;
    job.handle =
        xTaskCreateStatic(run, "periodic", 384, NULL, 1, job.stack, &job.task);
    if (!job.handle)
        return -1;
    TimerHandle_t timer = xTimerCreateStatic("release", job.period, pdTRUE,
                                             NULL, release_worker, &job.timer);
    if (!timer || xTimerStart(timer, 0) != pdPASS)
        return -1;
    vTaskStartScheduler();
    return -1;
}
