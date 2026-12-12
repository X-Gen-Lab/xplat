#include "esp_event.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "xp_devices.h"
#include <stdio.h>

static void address(void* owner, esp_event_base_t base, int32_t id,
                    void* data) {
    const ip_event_got_ip_t* event = data;
    if (event && event->ip_info.ip.addr)
        xEventGroupSetBits((EventGroupHandle_t)owner, 1);
}

void app_main(void) {
    esp_err_t status = esp_netif_init();
    if (status == ESP_OK)
        status = esp_event_loop_create_default();
    if (status != ESP_OK) {
        printf("Ethernet services unavailable error=%d\n", status);
        return;
    }
    EventGroupHandle_t lease = xEventGroupCreate();
    esp_event_handler_instance_t handler;
    status = lease
                 ? esp_event_handler_instance_register(
                       IP_EVENT, IP_EVENT_ETH_GOT_IP, address, lease, &handler)
                 : ESP_ERR_NO_MEM;
    if (status == ESP_OK) {
        if (!xp_devices_init())
            status = xp_idf_emac_error();
        else if (!(xEventGroupWaitBits(lease, 1, pdFALSE, pdTRUE,
                                       pdMS_TO_TICKS(30000)) &
                   1))
            status = ESP_ERR_TIMEOUT;
        /* Keep the event target live until detached or the entire event loop
         * has stopped. Never hold a pointer to a returning app_main task. */
        esp_err_t release = esp_event_handler_instance_unregister(
            IP_EVENT, IP_EVENT_ETH_GOT_IP, handler);
        if (release == ESP_OK) {
            vEventGroupDelete(lease);
            lease = NULL;
        } else
            printf("Ethernet event release failed error=%d\n", release);
        release = xp_idf_emac_stop();
        if (release != ESP_OK)
            release = xp_idf_emac_stop();
        if (release != ESP_OK) {
            printf("Ethernet driver retained status=%d release=%d\n", status,
                   release);
            return;
        }
    }
    esp_err_t release = esp_event_loop_delete_default();
    if (release == ESP_OK && lease)
        vEventGroupDelete(lease);
    printf("Ethernet lease status=%d release=%d\n", status, release);
}
