#include "esp_event.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "xp_devices.h"
#include <stdio.h>

static void address(void* owner, esp_event_base_t base, int32_t id,
                    void* data) {
    const ip_event_got_ip_t* event = data;
    if (event && event->ip_info.ip.addr)
        xTaskNotifyGive((TaskHandle_t)owner);
}

void app_main(void) {
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_event_handler_instance_t handler;
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_ETH_GOT_IP, address, xTaskGetCurrentTaskHandle(),
        &handler));
    esp_err_t status = ESP_OK;
    if (!xp_devices_init())
        status = xp_idf_emac_error();
    else if (!ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(30000)))
        status = ESP_ERR_TIMEOUT;
    printf("Ethernet lease status=%d\n", status);
    ESP_ERROR_CHECK(esp_event_handler_instance_unregister(
        IP_EVENT, IP_EVENT_ETH_GOT_IP, handler));
    ESP_ERROR_CHECK(xp_idf_emac_stop());
    ESP_ERROR_CHECK(esp_event_loop_delete_default());
}
