#ifndef XP_TEST_RUNTIME_DOUBLE_H
#define XP_TEST_RUNTIME_DOUBLE_H

#include "common.h"

#define CONFIG_FREERTOS_SMP           1
#define configNUMBER_OF_CORES         2
#define configMAX_PRIORITIES          10
#define configTICK_RATE_HZ            100
#define configMINIMAL_STACK_SIZE      512
#define tskNO_AFFINITY                (-1)
#define portBYTE_ALIGNMENT            16
#define portMAX_DELAY                 UINT32_MAX
#define portMUX_INITIALIZER_UNLOCKED  0
#define portENTER_CRITICAL_SAFE(lock) assert(++*(lock) == 1)
#define portEXIT_CRITICAL_SAFE(lock)  assert(--*(lock) == 0)
typedef int BaseType_t;
typedef int portMUX_TYPE;
typedef unsigned UBaseType_t;
typedef uint32_t TickType_t;
typedef uint8_t StackType_t;
typedef struct {
    int id;
} StaticTask_t;
typedef StaticTask_t* TaskHandle_t;
typedef void (*entry_fn)(void*);
enum { pdFAIL, pdPASS, eSetBits, eSuspended, eRunning };
int64_t esp_timer_get_time(void);
TaskHandle_t xTaskCreateStaticPinnedToCore(entry_fn fn, const char* name,
                                           unsigned depth, void* arg,
                                           unsigned priority,
                                           StackType_t* stack,
                                           StaticTask_t* control, int core);
int xTaskCreatePinnedToCore(entry_fn fn, const char* name, unsigned depth,
                            void* arg, unsigned priority, TaskHandle_t* handle,
                            int core);
TaskHandle_t xTaskGetCurrentTaskHandle(void);
TaskHandle_t xTaskGetCurrentTaskHandleForCore(int core);
int xTaskNotify(TaskHandle_t handle, uint32_t mask, int action);
int xTaskNotifyFromISR(TaskHandle_t handle, uint32_t mask, int action,
                       int* woken);
int xTaskNotifyWait(uint32_t clear_in, uint32_t clear_out, uint32_t* events,
                    uint32_t ticks);
unsigned uxTaskGetStackHighWaterMark(TaskHandle_t handle);
void vTaskSuspend(TaskHandle_t handle);
void vTaskDelete(TaskHandle_t handle);
void vTaskDelay(TickType_t ticks);
int eTaskGetState(TaskHandle_t handle);
#endif
