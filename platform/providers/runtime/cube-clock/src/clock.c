#include "rt_time.h"
#include "xplat_cube.h"
#ifdef USE_FREERTOS
#include "FreeRTOS.h"
#include "task.h"
#endif

uint32_t rt_now_ms(rt_port* port) {
    /* Time belongs to the running CPU domain, independent of I/O handles. */
    (void)port;
#ifdef USE_FREERTOS
    return xTaskGetTickCount();
#else
    return HAL_GetTick();
#endif
}
