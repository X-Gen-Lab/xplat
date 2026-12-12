#ifndef XP_IDF_RUNTIME_H
#define XP_IDF_RUNTIME_H

#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "rt_execution.h"
#include "rt_stream.h"
#include "rt_time.h"

#ifdef __cplusplus
extern "C" {
#endif

/** \file xp_idf_runtime.h
 * The application owns all configuration, contexts, streams and optional
 * static storage until return or successful join. Workers run in task
 * context and must return bounded steps. They must not suspend/delete
 * themselves or use the task's default notification slot.
 */
typedef struct {
    const void* device;
    rt_io (*read)(const void*, uint8_t*);
    rt_io (*write)(const void*, uint8_t);
} xp_idf_stream;

typedef enum {
    XP_IDF_DONE,
    XP_IDF_FAILED,
    XP_IDF_CANCELLED,
    XP_IDF_DEADLINE
} xp_idf_result;

typedef struct {
    rt_work_fn work;
    void* context;
    const xp_idf_stream* stream;
    uint16_t idle_ms;
    uint32_t period_ms;   /**< Zero runs READY immediately. Missed periods are
                             skipped. */
    uint32_t timeout_ms;  /**< Zero disables the cooperative deadline. */
    uint32_t stack_bytes; /**< ESP-IDF measures task stacks in bytes. */
    UBaseType_t priority;
    BaseType_t core; /**< A valid CPU index or tskNO_AFFINITY. */
    StackType_t*
        stack; /**< Both storage pointers NULL select dynamic allocation. */
    StaticTask_t* control;
} xp_idf_task_config;

typedef struct {
    TaskHandle_t handle;
    xp_idf_task_config config;
    xp_idf_result result;
    uint32_t stack_free_min;
    /* Internal signal lease. Never copy or move an active task. */
    unsigned signal_count;
    unsigned* accepting;
} xp_idf_task;

/** \brief Drive a worker synchronously in the calling FreeRTOS task.
 * Without a stream any I/O reports RT_FAULT. rt_execute uses that mode.
 * WAIT sleeps for idle_ms within the RTOS tick/scheduling resolution.
 */
int xp_idf_execute(rt_work_fn work, void* context, const xp_idf_stream* stream,
                   uint16_t idle_ms);
/** \brief Start from a zeroed or joined object in task context. Configuration
 * is copied. The owner serializes lifecycle operations, including join.
 */
esp_err_t xp_idf_task_start(xp_idf_task* task,
                            const xp_idf_task_config* config);
/** \brief Coalescing wake for WAIT_RX/WAIT_TX. Task context, no allocation. */
esp_err_t xp_idf_task_notify(const xp_idf_task* task);
/** \brief ISR only, from a FreeRTOS API eligible interrupt with cache on.
 * Pass the interrupt's yield flag. The interrupt handler requests a yield
 * after servicing its peripherals. Keep the task object alive until all
 * interrupt sources have been disabled and drained.
 */
BaseType_t xp_idf_task_notify_from_isr(const xp_idf_task* task,
                                       BaseType_t* woken);
/** \brief Request cancellation. Observed between steps, never in a callback. */
esp_err_t xp_idf_task_cancel(const xp_idf_task* task);
/** \brief Wait for worker suspension and delete it. A zero timeout polls.
 * On timeout the task remains owned and join must be retried. After ESP_OK,
 * result and stack_free_min (bytes) are available and storage is reusable.
 * In-flight notifications delay deletion. Before reusing or freeing the
 * task object, unregister all old producers and wait for them to quiesce.
 * One owner serializes start and join. Other tasks and ISRs may signal
 * a live object during join. Signals after worker retirement are refused.
 */
esp_err_t xp_idf_task_join(xp_idf_task* task, uint32_t timeout_ms);

#ifdef __cplusplus
}
#endif
#endif
