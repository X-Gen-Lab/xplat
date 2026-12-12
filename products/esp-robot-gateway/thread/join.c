#include "esp_event.h"
#include "esp_netif.h"
#include "esp_openthread.h"
#include "esp_openthread_lock.h"
#include "esp_openthread_netif_glue.h"
#include "esp_vfs_eventfd.h"
#include "nvs_flash.h"
#include "openthread/ip6.h"
#include "openthread/thread.h"
#include <stdio.h>

/* Factory commissioning supplies an operational dataset. Never form a new
 * network from generic Kconfig defaults or expose the material in logs. */
static esp_err_t load_dataset(otOperationalDatasetTlvs* tlvs) {
    nvs_handle_t store;
    esp_err_t status = nvs_open("xplat-robot", NVS_READONLY, &store);
    if (status != ESP_OK)
        return status;
    size_t size = sizeof tlvs->mTlvs;
    status = nvs_get_blob(store, "dataset", tlvs->mTlvs, &size);
    nvs_close(store);
    if (status != ESP_OK)
        return status;
    if (!size || size > UINT8_MAX)
        return ESP_ERR_INVALID_SIZE;
    tlvs->mLength = (uint8_t)size;
    otOperationalDataset dataset;
    if (otDatasetParseTlvs(tlvs, &dataset) != OT_ERROR_NONE ||
        !dataset.mComponents.mIsNetworkKeyPresent ||
        !dataset.mComponents.mIsNetworkNamePresent ||
        !dataset.mComponents.mIsChannelPresent ||
        !dataset.mComponents.mIsPanIdPresent)
        return ESP_ERR_INVALID_ARG;
    return ESP_OK;
}

static void changed(void* unused, esp_event_base_t base, int32_t id,
                    void* data) {
    if (id == OPENTHREAD_EVENT_ROLE_CHANGED && data) {
        const esp_openthread_role_changed_event_t* role = data;
        printf("Thread role %d -> %d\n", role->previous_role,
               role->current_role);
    }
}

void app_main(void) {
    static const esp_openthread_config_t config = {
        .netif_config = ESP_NETIF_DEFAULT_OPENTHREAD(),
        .platform_config = {.radio_config.radio_mode = RADIO_MODE_NATIVE,
                            .host_config.host_connection_mode =
                                HOST_CONNECTION_MODE_NONE,
                            .port_config = {.storage_partition_name = "nvs",
                                            .netif_queue_size = 10,
                                            .task_queue_size = 10}}};
    const esp_vfs_eventfd_config_t fds = {.max_fds = 3};
    otOperationalDatasetTlvs tlvs = {0};
    esp_err_t status = nvs_flash_init();
    if (status == ESP_OK)
        status = load_dataset(&tlvs);
    if (status != ESP_OK) {
        printf("Thread dataset unavailable error=%d\n", status);
        return;
    }
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_vfs_eventfd_register(&fds));
    ESP_ERROR_CHECK(esp_event_handler_register(
        OPENTHREAD_EVENT, OPENTHREAD_EVENT_ROLE_CHANGED, changed, NULL));
    ESP_ERROR_CHECK(esp_openthread_start(&config));
    if (!esp_openthread_lock_acquire(pdMS_TO_TICKS(2000)))
        status = ESP_ERR_TIMEOUT;
    else {
        status = esp_openthread_auto_start(&tlvs);
        if (status != ESP_OK) {
            otInstance* instance = esp_openthread_get_instance();
            if (otThreadSetEnabled(instance, false) != OT_ERROR_NONE ||
                otIp6SetEnabled(instance, false) != OT_ERROR_NONE)
                status = ESP_ERR_INVALID_STATE;
        }
        esp_openthread_lock_release();
    }
    if (status != ESP_OK) {
        printf("Thread startup failed error=%d\n", status);
        ESP_ERROR_CHECK(esp_openthread_stop());
        ESP_ERROR_CHECK(esp_event_handler_unregister(
            OPENTHREAD_EVENT, OPENTHREAD_EVENT_ROLE_CHANGED, changed));
        ESP_ERROR_CHECK(esp_vfs_eventfd_unregister());
        ESP_ERROR_CHECK(esp_event_loop_delete_default());
    }
}
