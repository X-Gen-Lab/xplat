#include "esp_system.h"
#include "esp_timer.h"
#include "xp_idf_runtime.h"
#include <stdio.h>

#define CHECK(condition)                                                       \
    do {                                                                       \
        if (!(condition)) {                                                    \
            printf("XPLAT runtime failed at line %d\n", __LINE__);             \
            return;                                                            \
        }                                                                      \
    } while (0)

static StackType_t stack[4096] __attribute__((aligned(portBYTE_ALIGNMENT)));
static StaticTask_t control;
static xp_idf_task task;
typedef struct {
    TaskHandle_t owner;
    unsigned calls;
    uint32_t started;
} sample;

static rt_interest tick(void* opaque, rt_port* port) {
    sample* counter = opaque;
    uint32_t now = rt_now_ms(port);
    if (counter->calls++ == 0)
        counter->started = now;
    return counter->calls >= 3 ? RT_WORK_DONE : RT_WORK_READY;
}

/* Immediately consume the published handle on the worker core. Reuse
 * exactly the same task object and, on alternate passes, stack and TCB. */
static rt_interest once(void* opaque, rt_port* port) {
    xp_idf_task* active = opaque;
    if (!port || active->handle != xTaskGetCurrentTaskHandle() ||
        xPortGetCoreID() != active->config.core ||
        xp_idf_task_join(active, 0) != ESP_ERR_INVALID_STATE)
        return RT_WORK_FAILED;
    return RT_WORK_DONE;
}

static rt_interest fail(void* opaque, rt_port* port) {
    (void)opaque;
    (void)port;
    return RT_WORK_FAILED;
}

static rt_interest blocked(void* opaque, rt_port* port) {
    (void)opaque;
    (void)port;
    return RT_WORK_WAIT_TX;
}

static rt_interest event(void* opaque, rt_port* port) {
    sample* counter = opaque;
    uint8_t ch;
    if (rt_read(port, &ch) != RT_FAULT || rt_write(port, 0) != RT_FAULT)
        return RT_WORK_FAILED;
    if (counter->calls++ == 0) {
        counter->started = rt_now_ms(port);
        xTaskNotifyGive(counter->owner);
        return RT_WORK_WAIT_RX;
    }
    return rt_elapsed(rt_now_ms(port), counter->started, 600) ? RT_WORK_FAILED
                                                              : RT_WORK_DONE;
}

static void interrupt(void* arg) {
    BaseType_t woken = pdFALSE;
    xp_idf_task* active = arg;
    sample* counter = active->config.context;
    if (xp_idf_task_notify_from_isr(active, &woken) == pdPASS)
        vTaskNotifyGiveFromISR(counter->owner, &woken);
    if (woken)
        esp_timer_isr_dispatch_need_yield();
}

void app_main(void) {
    static sample counter;
    counter.owner = xTaskGetCurrentTaskHandle();
    CHECK(rt_execute(NULL, NULL, 1) != 0 && rt_execute(tick, &counter, 0) != 0);
    CHECK(rt_execute(fail, NULL, 5) != 0);
    CHECK(rt_execute(tick, &counter, 5) == 0 && counter.calls == 3);
    CHECK(rt_elapsed(1, UINT32_MAX, 2));
    counter.calls = 0;
    xp_idf_task_config config = {.work = tick,
                                 .context = &counter,
                                 .idle_ms = 800,
                                 .period_ms = 20,
                                 .timeout_ms = 1500,
                                 .stack_bytes = sizeof stack,
                                 .priority = tskIDLE_PRIORITY + 2,
                                 .core = configNUMBER_OF_CORES,
                                 .stack = stack,
                                 .control = &control};
    CHECK(xp_idf_task_start(&task, &config) == ESP_ERR_INVALID_ARG);
    config.core = configNUMBER_OF_CORES - 1;
    CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
    CHECK(xp_idf_task_start(&task, &config) == ESP_ERR_INVALID_STATE);
    CHECK(xp_idf_task_join(&task, 2000) == ESP_OK &&
          task.result == XP_IDF_DONE);
    CHECK(counter.calls == 3 &&
          rt_elapsed(rt_now_ms(NULL), counter.started, 39));
    CHECK(task.stack_free_min > 0 && task.stack_free_min < sizeof stack);
    uint32_t remaining = task.stack_free_min;
    config.work = blocked;
    config.period_ms = 0;
    CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
    CHECK(xp_idf_task_join(&task, 0) == ESP_ERR_TIMEOUT);
    CHECK(xp_idf_task_cancel(&task) == ESP_OK);
    CHECK(xp_idf_task_join(&task, 2000) == ESP_OK &&
          task.result == XP_IDF_CANCELLED);
    CHECK(xp_idf_task_notify(&task) == ESP_ERR_INVALID_STATE);
    config.timeout_ms = 40;
    config.stack = NULL;
    config.control = NULL;
    config.core = tskNO_AFFINITY;
    CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
    CHECK(xp_idf_task_join(&task, 2000) == ESP_OK &&
          task.result == XP_IDF_DEADLINE);
    config.work = fail;
    CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
    CHECK(xp_idf_task_join(&task, 2000) == ESP_OK &&
          task.result == XP_IDF_FAILED);
    config.work = event;
    config.timeout_ms = 1500;
    for (unsigned use_isr = 0; use_isr <= 1; ++use_isr) {
        counter.calls = 0;
        CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
        CHECK(ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(1500)) == 1);
        if (use_isr) {
            const esp_timer_create_args_t args = {.callback = interrupt,
                                                  .arg = &task,
                                                  .dispatch_method =
                                                      ESP_TIMER_ISR,
                                                  .name = "xp-isr"};
            esp_timer_handle_t timer;
            CHECK(esp_timer_create(&args, &timer) == ESP_OK);
            CHECK(esp_timer_start_once(timer, 20000) == ESP_OK);
            /* Wait until this one-shot interrupt has fired before join. */
            CHECK(ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(1000)) == 1);
            CHECK(!esp_timer_is_active(timer));
            CHECK(esp_timer_delete(timer) == ESP_OK);
        } else {
            CHECK(xp_idf_task_notify(&task) == ESP_OK);
        }
        CHECK(xp_idf_task_join(&task, 2000) == ESP_OK &&
              task.result == XP_IDF_DONE);
        CHECK(counter.calls == 2);
    }
    config.work = once;
    config.context = &task;
    const unsigned repetitions = 32;
    uint32_t heap_before = esp_get_free_heap_size();
    for (unsigned i = 0; i < repetitions; ++i) {
        config.core = (i / 2) % configNUMBER_OF_CORES;
        config.stack = i & 1 ? stack : NULL;
        config.control = i & 1 ? &control : NULL;
        CHECK(xp_idf_task_start(&task, &config) == ESP_OK);
        CHECK(xp_idf_task_join(&task, 2000) == ESP_OK);
        CHECK(task.result == XP_IDF_DONE && !task.handle &&
              task.stack_free_min > 0 && task.stack_free_min < sizeof stack);
        CHECK(xp_idf_task_cancel(&task) == ESP_ERR_INVALID_STATE);
        CHECK(xp_idf_task_join(&task, 0) == ESP_ERR_INVALID_STATE);
    }
    uint32_t heap_after = esp_get_free_heap_size();
    CHECK(heap_after >= heap_before);
    printf("XPLAT PASS runtime cores=%u min_free_stack_bytes=%u min_heap=%u "
           "reuses=%u heap_before=%u heap_after=%u\n",
           (unsigned)configNUMBER_OF_CORES, (unsigned)remaining,
           (unsigned)esp_get_minimum_free_heap_size(), repetitions,
           (unsigned)heap_before, (unsigned)heap_after);
}
