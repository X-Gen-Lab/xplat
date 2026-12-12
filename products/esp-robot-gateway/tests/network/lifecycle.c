#include "esp_event.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "xp_idf_network.h"
#include <stdio.h>

static bool offline_session(void) {
    const uint8_t sample[] = {0x7d, 0x7e};
    ESP_ERROR_CHECK(xp_idf_network_start("localhost", 8883, false));
    if (xp_idf_network_start("localhost", 8883, false) != ESP_ERR_INVALID_STATE)
        return false;
    /* Wait for the real MQTT task to report failure. No station or other
     * IP interface is brought up in this model. */
    xp_idf_network_status report = {0};
    for (unsigned ms = 0; ms < 6000; ms += 100) {
        report = xp_idf_network_step(ms);
        if (report.failures)
            break;
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    if (report.ip || report.broker || !report.failures || report.connections ||
        report.dropped || !report.last_error ||
        xp_idf_network_publish(sample, sizeof sample) !=
            ESP_ERR_INVALID_STATE ||
        xp_idf_network_publish(sample, 0) != ESP_ERR_INVALID_ARG ||
        xp_idf_network_datagram("127.0.0.1", 8884, sample, sizeof sample) !=
            ESP_ERR_INVALID_STATE ||
        xp_idf_network_datagram("invalid", 8884, sample, sizeof sample) !=
            ESP_ERR_INVALID_ARG ||
        xp_idf_network_step(6000).dropped != 1)
        return false;
    ESP_ERROR_CHECK(xp_idf_network_stop());
    ESP_ERROR_CHECK(xp_idf_network_stop());
    return xp_idf_network_step(6100).last_error == ESP_ERR_INVALID_STATE &&
           xp_idf_network_publish(sample, sizeof sample) ==
               ESP_ERR_INVALID_STATE;
}

void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    bool success =
        xp_idf_network_start("", 8883, false) == ESP_ERR_INVALID_ARG &&
        xp_idf_network_start("invalid/path", 8883, true) ==
            ESP_ERR_INVALID_ARG &&
        offline_session();
    vTaskDelay(pdMS_TO_TICKS(100));
    uint32_t before = esp_get_free_heap_size();
    unsigned cycles = 0;
    while (success && cycles < 12) {
        if (cycles % 2 == 0)
            success = offline_session();
        else {
            /* Stop immediately, even before receiving a broker error. */
            ESP_ERROR_CHECK(xp_idf_network_start("localhost", 8883, false));
            ESP_ERROR_CHECK(xp_idf_network_stop());
        }
        ++cycles;
    }
    vTaskDelay(pdMS_TO_TICKS(100));
    uint32_t after = esp_get_free_heap_size();
    success = success && after + 512u >= before;
    ESP_ERROR_CHECK(xp_idf_network_stop());
    ESP_ERROR_CHECK(esp_event_loop_delete_default());
    ESP_ERROR_CHECK(nvs_flash_deinit());
    printf("Network lifecycle %s cycles=%u before=%lu after=%lu\n",
           success ? "PASS" : "FAIL", cycles, (unsigned long)before,
           (unsigned long)after);
}
