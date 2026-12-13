#include "bridge.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "xp_devices.h"
#include "xp_idf_io.h"
#include <stdio.h>

static const xp_idf_uart* const ports[] = {&xp_port_robot_esp_up,
                                           &xp_port_robot_esp_down};

static uint32_t now_ms(void) {
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static void route(robot_bridge* bridge) {
    bridge_output out = {0};
    size_t sent = 0;
    uint32_t queued = 0;
    unsigned side = LINUX_SIDE;
    for (;;) {
        uint32_t now = now_ms();
        (void)bridge_expire(bridge, now);
        for (unsigned n = 0; n < 128; ++n) {
            if (sent < out.count) {
                if (now - queued >= BRIDGE_TIMEOUT_MS)
                    return;
                rt_io rc =
                    xp_idf_uart_write(ports[out.destination], out.wire[sent]);
                if (rc == RT_WAIT)
                    break;
                if (rc != RT_OK)
                    return;
                ++sent;
                continue;
            }
            uint8_t byte;
            side ^= 1u;
            rt_io rc = xp_idf_uart_read(ports[side], &byte);
            if (rc == RT_WAIT)
                continue;
            if (rc != RT_OK)
                return;
            if (bridge_feed(bridge, side, byte, now, &out)) {
                sent = 0;
                queued = now;
            }
        }
        vTaskDelay(1);
    }
}

void app_main(void) {
    static robot_bridge bridge;
    if (bridge_open(&bridge) && xp_devices_init()) {
        puts("Gateway ready R/1 UART2=115200 UART1=9600");
        route(&bridge);
    }
    /* Stop forwarding. Independent STM32 leases expire on loss of traffic. */
    esp_err_t released = xp_idf_io_release_all();
    printf("Gateway offline io=%d cleanup=%d\n", (int)xp_idf_io_error(),
           (int)released);
}
