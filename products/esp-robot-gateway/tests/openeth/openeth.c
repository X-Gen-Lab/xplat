#include "esp_eth.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "settings.h"
#include "xp_idf_network.h"
#include <stdio.h>
#include <sys/time.h>

static void address(void* owner, esp_event_base_t base, int32_t id,
                    void* data) {
    if (data && ((ip_event_got_ip_t*)data)->ip_info.ip.addr)
        xTaskNotifyGive((TaskHandle_t)owner);
}

static void send_sample(const char* payload) {
    const uint8_t* message = (const uint8_t*)payload;
    ESP_ERROR_CHECK(xp_idf_network_publish(message, 7));
    ESP_ERROR_CHECK(xp_idf_network_datagram("10.0.2.2", TEST_PORT, message, 7));
    printf("Submitted %s\n", payload);
}

void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    struct timeval local_clock = {.tv_sec = TEST_TIME};
    if (settimeofday(&local_clock, NULL))
        return;
    esp_netif_config_t net = ESP_NETIF_DEFAULT_ETH();
    esp_netif_t* netif = esp_netif_new(&net);
    eth_mac_config_t mac_config = ETH_MAC_DEFAULT_CONFIG();
    eth_phy_config_t phy_config = ETH_PHY_DEFAULT_CONFIG();
    phy_config.autonego_timeout_ms = 100;
    esp_eth_mac_t* mac = esp_eth_mac_new_openeth(&mac_config);
    esp_eth_phy_t* phy = esp_eth_phy_new_dp83848(&phy_config);
    if (!mac || !phy || !netif)
        return;
    esp_eth_config_t cfg = ETH_DEFAULT_CONFIG(mac, phy);
    esp_eth_handle_t driver = NULL;
    ESP_ERROR_CHECK(esp_eth_driver_install(&cfg, &driver));
    esp_eth_netif_glue_handle_t glue = esp_eth_new_netif_glue(driver);
    ESP_ERROR_CHECK(esp_netif_attach(netif, glue));
    ESP_ERROR_CHECK(esp_event_handler_register(
        IP_EVENT, IP_EVENT_ETH_GOT_IP, address, xTaskGetCurrentTaskHandle()));
    ESP_ERROR_CHECK(esp_eth_start(driver));
    if (!ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(15000)))
        return;
    puts("OpenETH ready");
    ESP_ERROR_CHECK(xp_idf_network_start("10.0.2.2", TEST_PORT, false));
    bool submitted = false, down = false, recovered = false;
    for (uint32_t ms = 0; ms < 90000; ms += 100) {
        xp_idf_network_status status = xp_idf_network_step(ms);
        if (!submitted && status.broker) {
            send_sample("round-1");
            submitted = true;
        } else if (submitted && !status.broker && !down) {
            const uint8_t offline[] = "offline";
            if (!status.ip || !status.failures || !status.last_error ||
                xp_idf_network_publish(offline, 7) != ESP_ERR_INVALID_STATE ||
                xp_idf_network_step(ms).dropped != 1)
                return;
            ESP_ERROR_CHECK(
                xp_idf_network_datagram("10.0.2.2", TEST_PORT, offline, 7));
            puts("Broker disconnected");
            down = true;
        } else if (status.broker && down && status.connections >= 2) {
            send_sample("round-2");
            recovered = true;
            vTaskDelay(pdMS_TO_TICKS(2000));
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    ESP_ERROR_CHECK(xp_idf_network_stop());
    ESP_ERROR_CHECK(xp_idf_network_stop());
    if (recovered) {
        recovered = false;
        ESP_ERROR_CHECK(xp_idf_network_start("10.0.2.2", TEST_PORT, false));
        for (uint32_t ms = 0; ms < 30000; ms += 100) {
            xp_idf_network_status next = xp_idf_network_step(ms);
            if (next.broker) {
                if (!next.ip || next.connections != 1 || next.dropped != 0)
                    return;
                send_sample("round-3");
                recovered = true;
                vTaskDelay(pdMS_TO_TICKS(2000));
                break;
            }
            vTaskDelay(pdMS_TO_TICKS(100));
        }
        ESP_ERROR_CHECK(xp_idf_network_stop());
    }
    ESP_ERROR_CHECK(
        esp_event_handler_unregister(IP_EVENT, IP_EVENT_ETH_GOT_IP, address));
    ESP_ERROR_CHECK(esp_eth_stop(driver));
    ESP_ERROR_CHECK(esp_eth_del_netif_glue(glue));
    esp_netif_destroy(netif);
    ESP_ERROR_CHECK(esp_eth_driver_uninstall(driver));
    ESP_ERROR_CHECK(phy->del(phy));
    ESP_ERROR_CHECK(mac->del(mac));
    ESP_ERROR_CHECK(esp_event_loop_delete_default());
    ESP_ERROR_CHECK(nvs_flash_deinit());
    puts(recovered ? "Recovery PASS" : "Recovery failed");
}
