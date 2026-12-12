#include "xp_idf_runtime.h"
#include <setjmp.h>
#include <stdio.h>

/* Drive two precise scheduling windows, with no timing assumptions. The
 * higher-priority worker runs before create returns. The SMP scheduler can
 * report eSuspended before the last core switches away. */
static xp_idf_task task;
static StaticTask_t owner, control;
static StackType_t stack[1024] __attribute__((aligned(portBYTE_ALIGNMENT)));
static TaskHandle_t current = &owner;
static entry_fn entry;
static jmp_buf back;
static int64_t now;
static uint32_t pending;
static unsigned steps, deleted;
static bool suspended, switched, failed_create, observed_early, overlap;

int64_t esp_timer_get_time(void) {
    return now;
}
TaskHandle_t xTaskGetCurrentTaskHandle(void) {
    return current;
}
TaskHandle_t xTaskGetCurrentTaskHandleForCore(int core) {
    return core == 1 && !switched ? &control : &owner;
}
static void dispatch(void) {
    current = &control;
    if (!setjmp(back))
        entry(&task);
    current = &owner;
}
static void create(entry_fn fn, void* arg) {
    assert(arg == &task);
    entry = fn;
    pending = 0;
    suspended = switched = false;
    dispatch();
}
TaskHandle_t xTaskCreateStaticPinnedToCore(entry_fn fn, const char* name,
                                           unsigned depth, void* arg,
                                           unsigned priority,
                                           StackType_t* memory,
                                           StaticTask_t* tcb, int core) {
    assert(name && depth == sizeof stack && priority == 2 && memory == stack &&
           tcb == &control && core == 1);
    create(fn, arg);
    return &control;
}
int xTaskCreatePinnedToCore(entry_fn fn, const char* name, unsigned depth,
                            void* arg, unsigned priority, TaskHandle_t* handle,
                            int core) {
    assert(name && depth == sizeof stack && priority == 2 && core == 1);
    if (failed_create)
        return pdFAIL;
    create(fn, arg);
    *handle = &control;
    return pdPASS;
}
void vTaskSuspend(TaskHandle_t handle) {
    assert(!handle && current == &control);
    suspended = true;
    longjmp(back, 1);
}
void vTaskDelete(TaskHandle_t handle) {
    assert(handle == &control && suspended && switched && !overlap);
    ++deleted;
}
void vTaskDelay(TickType_t ticks) {
    now += (int64_t)ticks * 10000;
}
unsigned uxTaskGetStackHighWaterMark(TaskHandle_t handle) {
    assert(!handle);
    return 128;
}
int eTaskGetState(TaskHandle_t handle) {
    assert(handle == &control);
    return suspended ? eSuspended : eRunning;
}
int xTaskNotifyWait(uint32_t clear_in, uint32_t clear_out, uint32_t* events,
                    uint32_t ticks) {
    assert(clear_in == 0);
    if (!pending && ticks == portMAX_DELAY)
        longjmp(back, 1);
    *events = pending;
    pending &= ~clear_out;
    if (!*events)
        vTaskDelay(ticks);
    return *events != 0;
}
int xTaskNotify(TaskHandle_t handle, uint32_t mask, int action) {
    assert(handle == &control && action == eSetBits);
    pending |= mask;
    if (overlap) {
        dispatch();
        switched = true;
        /* Simulate a join while the native notification still has a handle. */
        assert(xp_idf_task_join(&task, 0) == ESP_ERR_TIMEOUT);
    }
    return pdPASS;
}
int xTaskNotifyFromISR(TaskHandle_t handle, uint32_t mask, int action,
                       int* woken) {
    assert(woken);
    *woken = 1;
    return xTaskNotify(handle, mask, action);
}
static rt_interest work(void* context, rt_port* port) {
    assert(context == &task && port);
    ++steps;
    observed_early |= task.handle != current;
    return RT_WORK_DONE;
}
int main(void) {
    xp_idf_task_config cfg = {.work = work,
                              .context = &task,
                              .idle_ms = 5,
                              .stack_bytes = sizeof stack,
                              .priority = 2,
                              .core = 1};
    failed_create = true;
    assert(xp_idf_task_start(&task, &cfg) == ESP_ERR_NO_MEM && !task.handle);
    failed_create = false;
    assert(xp_idf_task_start(&task, &cfg) == ESP_OK);
    assert(!observed_early);
    dispatch();
    assert(steps == 1 && suspended);
    assert(xp_idf_task_join(&task, 1) == ESP_ERR_TIMEOUT && deleted == 0);
    switched = true;
    assert(xp_idf_task_join(&task, 0) == ESP_OK && deleted == 1);
    assert(xp_idf_task_notify(&task) == ESP_ERR_INVALID_STATE);
    cfg.control = &control;
    cfg.stack = stack;
    for (unsigned i = 0; i < 3; ++i) {
        int woken = 0;
        assert(xp_idf_task_start(&task, &cfg) == ESP_OK);
        assert(xp_idf_task_start(&task, &cfg) == ESP_ERR_INVALID_STATE);
        overlap = true;
        if (i == 0)
            assert(xp_idf_task_notify(&task) == ESP_OK);
        if (i == 1)
            assert(xp_idf_task_notify_from_isr(&task, &woken) == pdPASS &&
                   woken);
        if (i == 2)
            assert(xp_idf_task_cancel(&task) == ESP_OK);
        overlap = false;
        assert(xp_idf_task_notify_from_isr(&task, &woken) == pdFAIL);
        assert(xp_idf_task_join(&task, 0) == ESP_OK);
        assert(task.result == (i == 2 ? XP_IDF_CANCELLED : XP_IDF_DONE));
        assert(task.stack_free_min == 128 && deleted == i + 2);
    }
    now = (int64_t)UINT32_MAX * 1000;
    uint32_t before = rt_now_ms(NULL);
    now += 2000;
    assert(rt_now_ms(NULL) == 1 && rt_elapsed(rt_now_ms(NULL), before, 2));
    return 0;
}
