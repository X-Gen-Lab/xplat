#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include <stdio.h>
#include <string.h>

#if !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE ||                                  \
    !CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
#error This engineering OTA test requires both rollback and native signed updates.
#endif

static const char* state_name(const esp_partition_t* part) {
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(part, &state) != ESP_OK)
        return "untracked";
    switch (state) {
        case ESP_OTA_IMG_NEW:
            return "new";
        case ESP_OTA_IMG_PENDING_VERIFY:
            return "pending";
        case ESP_OTA_IMG_VALID:
            return "valid";
        case ESP_OTA_IMG_INVALID:
            return "invalid";
        case ESP_OTA_IMG_ABORTED:
            return "aborted";
        default:
            return "undefined";
    }
}

#if !XPLAT_STAGE_reject
extern const uint8_t next_image[] asm("_binary_next_image_start");
extern const uint8_t next_end[] asm("_binary_next_image_end");

/* The only candidate source in this engineering build is a linked resource.
 * Copy into RAM before writing the inactive flash partition. */
static esp_err_t stage(const esp_partition_t* slot, size_t length) {
    esp_ota_handle_t handle;
    uint8_t buffer[512];
    size_t offset = 0;
    esp_err_t err = esp_ota_begin(slot, length, &handle);
    if (err != ESP_OK)
        return err;
    while (offset < length) {
        size_t chunk = length - offset;
        if (chunk > sizeof buffer)
            chunk = sizeof buffer;
        memcpy(buffer, next_image + offset, chunk);
        err = esp_ota_write(handle, buffer, chunk);
        if (err != ESP_OK) {
            esp_ota_abort(handle);
            return err;
        }
        offset += chunk;
    }
    return esp_ota_end(handle);
}

static void install(const esp_partition_t* slot) {
    size_t length = (size_t)(next_end - next_image);
    ESP_ERROR_CHECK(stage(slot, length));
    ESP_LOGI("ota",
             "native validation passed; remaining stack high-water %u bytes",
             (unsigned)uxTaskGetStackHighWaterMark(NULL));
    ESP_ERROR_CHECK(esp_ota_set_boot_partition(slot));
    printf("XP021 selected=%s bytes=%u\n", slot->label, (unsigned)length);
    fflush(stdout);
    esp_restart();
}
#endif

void app_main(void) {
    const esp_partition_t* run = esp_ota_get_running_partition();
    const esp_partition_t* next = esp_ota_get_next_update_partition(NULL);
    const char* state = state_name(run);
    printf("XP021 boot=%s slot=%s state=%s\n",
           esp_app_get_description()->version, run->label, state);
    fflush(stdout);
    if (!next || next->address == run->address)
        return;
#if XPLAT_STAGE_base
    /* Remove only the RSA signature sector; the native image digest remains. */
    size_t length = (size_t)(next_end - next_image);
    if (length <= 4096u || length > next->size)
        return;
    esp_err_t denied = stage(next, length - 4096u);
    printf("XP021 no-signature=%s boot-slot=%s\n", esp_err_to_name(denied),
           esp_ota_get_boot_partition()->label);
    if (denied != ESP_ERR_OTA_VALIDATE_FAILED ||
        esp_ota_get_boot_partition()->address != run->address)
        return;
    install(next);
#elif XPLAT_STAGE_ready
    if (strcmp(state, "pending") == 0) {
        /* Fixed test self-check: expected slot, native on-flash descriptor and
         * rollback metadata. A product supplies its hardware health checks. */
        esp_app_desc_t desc;
        ESP_ERROR_CHECK(esp_ota_get_partition_description(run, &desc));
        if (strcmp(run->label, "ota_1") != 0 ||
            strcmp(desc.version, "ready") != 0) {
            ESP_ERROR_CHECK(esp_ota_mark_app_invalid_rollback_and_reboot());
            return;
        }
        ESP_ERROR_CHECK(esp_ota_mark_app_valid_cancel_rollback());
        printf("XP021 confirmed=%s state=%s\n", run->label, state_name(run));
        install(next);
    } else {
        printf("XP021 settled=%s state=%s rejected=%s state=%s\n", run->label,
               state, next->label, state_name(next));
    }
#else
    if (strcmp(state, "pending") != 0 || !esp_ota_check_rollback_is_possible())
        return;
    puts("XP021 self-test=failed rollback=requested");
    fflush(stdout);
    ESP_ERROR_CHECK(esp_ota_mark_app_invalid_rollback_and_reboot());
#endif
}
