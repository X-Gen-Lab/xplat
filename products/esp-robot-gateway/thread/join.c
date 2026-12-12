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
    if (status != ESP_OK) {
        printf("Thread storage unavailable error=%d\n", status);
        return;
    }
    status = load_dataset(&tlvs);
    if (status != ESP_OK) {
        printf("Thread dataset unavailable error=%d\n", status);
        goto storage;
    }
    status = esp_netif_init();
    if (status == ESP_OK)
        status = esp_event_loop_create_default();
    if (status != ESP_OK)
        goto storage;
    status = esp_vfs_eventfd_register(&fds);
    if (status != ESP_OK)
        goto loop;
    esp_event_handler_instance_t handler;
    status = esp_event_handler_instance_register(OPENTHREAD_EVENT,
                                                 OPENTHREAD_EVENT_ROLE_CHANGED,
                                                 changed, NULL, &handler);
    if (status != ESP_OK)
        goto descriptors;
    status = esp_openthread_start(&config);
    if (status != ESP_OK)
        goto events;
    if (!esp_openthread_lock_acquire(pdMS_TO_TICKS(2000)))
        status = ESP_ERR_TIMEOUT;
    else {
        status = esp_openthread_auto_start(&tlvs);
        if (status != ESP_OK) {
            otInstance* instance = esp_openthread_get_instance();
            otError radio = otThreadSetEnabled(instance, false);
            otError ip = otIp6SetEnabled(instance, false);
            if (radio != OT_ERROR_NONE || ip != OT_ERROR_NONE)
                status = ESP_ERR_INVALID_STATE;
        }
        esp_openthread_lock_release();
    }
    if (status == ESP_OK)
        return; /* The OpenThread worker owns its services until shutdown. */
    esp_err_t release = esp_openthread_stop();
    if (release != ESP_OK) {
        /* The native worker may still use its storage, eventfds and loop. */
        printf("Thread worker retained status=%d release=%d\n", status,
               release);
        return;
    }
events:
    release = esp_event_handler_instance_unregister(
        OPENTHREAD_EVENT, OPENTHREAD_EVENT_ROLE_CHANGED, handler);
    if (release != ESP_OK)
        printf("Thread handler release failed error=%d\n", release);
descriptors:
    release = esp_vfs_eventfd_unregister();
    if (release != ESP_OK)
        printf("Thread descriptors release failed error=%d\n", release);
loop:
    release = esp_event_loop_delete_default();
    if (release != ESP_OK)
        printf("Thread event release failed error=%d\n", release);
storage:
    release = nvs_flash_deinit();
    printf("Thread startup failed error=%d storage=%d\n", status, release);
}
