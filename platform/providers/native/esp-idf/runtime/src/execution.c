#include "esp_timer.h"
#include "xp_idf_runtime.h"

#define WAKE   UINT32_C(1)
#define CANCEL UINT32_C(2)

struct rt_port {
    const xp_idf_stream* stream;
};

uint32_t rt_now_ms(rt_port* port) {
    (void)port;
    return (uint32_t)(esp_timer_get_time() / 1000);
}

rt_io rt_read(rt_port* port, uint8_t* octet) {
    if (!port || !octet || !port->stream)
        return RT_FAULT;
    return port->stream->read(port->stream->device, octet);
}

rt_io rt_write(rt_port* port, uint8_t octet) {
    if (!port || !port->stream)
        return RT_FAULT;
    return port->stream->write(port->stream->device, octet);
}

static bool valid(const xp_idf_task_config* config) {
    if (!config || !config->work || !config->idle_ms || config->idle_ms > 32767)
        return false;
    const xp_idf_stream* s = config->stream;
    return !s || (s->device && s->read && s->write);
}

/* All waits here are bounded by idle_ms. Preserve a minimum of one tick
 * for positive sub-tick waits, and recompute from the monotonic clock. */
static TickType_t wait_ticks(int64_t us) {
    if (us <= 0)
        return 0;
    TickType_t ticks = (TickType_t)(us * configTICK_RATE_HZ / 1000000);
    return ticks ? ticks : 1;
}

static xp_idf_result run(const xp_idf_task_config* config) {
    rt_port port = {config->stream};
    const int64_t start = esp_timer_get_time();
    const int64_t period = (int64_t)config->period_ms * 1000;
    const int64_t deadline = config->timeout_ms
                                 ? start + (int64_t)config->timeout_ms * 1000
                                 : INT64_MAX;
    const int64_t idle = (int64_t)config->idle_ms * 1000;
    int64_t release = start;
    rt_interest next = RT_WORK_READY;
    for (;;) {
        int64_t now = esp_timer_get_time();
        if (now >= deadline)
            return XP_IDF_DEADLINE;
        int64_t until = next == RT_WORK_READY ? release : now + idle;
        if (until > deadline)
            until = deadline;
        if (until > now + idle)
            until = now + idle;
        uint32_t events = 0;
        (void)xTaskNotifyWait(0, UINT32_MAX, &events, wait_ticks(until - now));
        if (events & CANCEL)
            return XP_IDF_CANCELLED;
        now = esp_timer_get_time();
        if (now >= deadline)
            return XP_IDF_DEADLINE;
        if (next == RT_WORK_READY && now < release)
            continue;
        next = config->work(config->context, &port);
        now = esp_timer_get_time();
        if (next == RT_WORK_FAILED)
            return XP_IDF_FAILED;
        if (now >= deadline)
            return XP_IDF_DEADLINE;
        switch (next) {
            case RT_WORK_DONE:
                return XP_IDF_DONE;
            case RT_WORK_READY:
                if (period && now >= release)
                    release += (1 + (now - release) / period) * period;
                break;
            case RT_WORK_WAIT_TX:
            case RT_WORK_WAIT_RX:
                break;
            default:
                return XP_IDF_FAILED;
        }
    }
}

int xp_idf_execute(rt_work_fn work, void* context, const xp_idf_stream* stream,
                   uint16_t idle_ms) {
    const xp_idf_task_config config = {
        .work = work, .context = context, .stream = stream, .idle_ms = idle_ms};
    return !valid(&config) || run(&config) != XP_IDF_DONE;
}

int rt_execute(rt_work_fn work, void* context, uint16_t idle_ms) {
    return xp_idf_execute(work, context, NULL, idle_ms);
}

static void worker(void* argument) {
    xp_idf_task* task = argument;
    task->result = run(&task->config);
    task->stack_free_min = uxTaskGetStackHighWaterMark(NULL);
    /* A self-delete defers reclamation to Idle. Instead the owner deletes
     * this suspended, off-CPU task and can then reuse static stack/TCB. */
    for (;;)
        vTaskSuspend(NULL);
}

esp_err_t xp_idf_task_start(xp_idf_task* task,
                            const xp_idf_task_config* config) {
    if (!task || !valid(config) || config->priority >= configMAX_PRIORITIES ||
        config->stack_bytes < configMINIMAL_STACK_SIZE ||
        config->stack_bytes % portBYTE_ALIGNMENT ||
        (config->core != tskNO_AFFINITY &&
         (unsigned)config->core >= configNUMBER_OF_CORES) ||
        (!config->stack != !config->control) ||
        (uintptr_t)config->stack % portBYTE_ALIGNMENT)
        return ESP_ERR_INVALID_ARG;
    if (task->handle)
        return ESP_ERR_INVALID_STATE;
    task->config = *config;
    TaskHandle_t handle = NULL;
    if (config->stack) {
        handle = xTaskCreateStaticPinnedToCore(
            worker, "xp-work", config->stack_bytes, task, config->priority,
            config->stack, config->control, config->core);
    } else if (xTaskCreatePinnedToCore(worker, "xp-work", config->stack_bytes,
                                       task, config->priority, &handle,
                                       config->core) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    if (!handle)
        return ESP_ERR_NO_MEM;
    task->handle = handle;
    return ESP_OK;
}

static esp_err_t signal_worker(const xp_idf_task* task, uint32_t mask) {
    if (!task || !task->handle)
        return ESP_ERR_INVALID_STATE;
    return xTaskNotify(task->handle, mask, eSetBits) == pdPASS ? ESP_OK
                                                               : ESP_FAIL;
}

esp_err_t xp_idf_task_notify(const xp_idf_task* task) {
    return signal_worker(task, WAKE);
}

BaseType_t xp_idf_task_notify_from_isr(const xp_idf_task* task,
                                       BaseType_t* woken) {
    if (!task || !task->handle || !woken)
        return pdFAIL;
    return xTaskNotifyFromISR(task->handle, WAKE, eSetBits, woken);
}

esp_err_t xp_idf_task_cancel(const xp_idf_task* task) {
    return signal_worker(task, CANCEL);
}

esp_err_t xp_idf_task_join(xp_idf_task* task, uint32_t timeout_ms) {
    if (!task || !task->handle || task->handle == xTaskGetCurrentTaskHandle())
        return ESP_ERR_INVALID_STATE;
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000;
    while (eTaskGetState(task->handle) != eSuspended) {
        if (esp_timer_get_time() >= deadline)
            return ESP_ERR_TIMEOUT;
        vTaskDelay(1);
    }
    vTaskDelete(task->handle);
    task->handle = NULL;
    return ESP_OK;
}
