#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mbedtls/sha256.h"
#include "sdkconfig.h"
#include "xp_idf_ota.h"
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
static esp_err_t stage(xp_idf_ota* job, size_t length, bool wrong_digest,
                       const uint8_t* other_sector) {
    uint8_t buffer[4096];
    uint8_t digest[32];
    size_t offset = 0;
    if (other_sector) {
        if (length < sizeof buffer || length % sizeof buffer)
            return ESP_ERR_INVALID_SIZE;
        memcpy(digest, other_sector, sizeof digest);
    } else if (mbedtls_sha256(next_image, length, digest, 0))
        return ESP_FAIL;
    if (wrong_digest)
        digest[0] ^= 1;
    esp_err_t err = xp_idf_ota_prepare(job, length, digest);
    if (err != ESP_OK)
        return err;
    while (offset < length) {
        size_t chunk = length - offset;
        if (chunk > sizeof buffer)
            chunk = sizeof buffer;
        const uint8_t* data = next_image + offset;
        if (other_sector && offset + chunk == length)
            data = other_sector + sizeof digest;
        memcpy(buffer, data, chunk);
        err = xp_idf_ota_write(job, buffer, chunk);
        if (err != ESP_OK)
            return err;
        offset += chunk;
    }
    return xp_idf_ota_verify(job);
}

#if XPLAT_STAGE_base
static bool reject_faults(const esp_partition_t* run, size_t length) {
    xp_idf_ota job = {0};
    uint8_t digest[32] = {0}, invalid = 0, header[16];
    memcpy(header, next_image, sizeof header);
    if (xp_idf_ota_activate(&job) != ESP_ERR_INVALID_STATE)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_prepare(&job, length, digest));
    xp_idf_ota second = {0};
    if (xp_idf_ota_prepare(&second, length, digest) != ESP_ERR_INVALID_STATE)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_write(&job, header, sizeof header));
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    if (xp_idf_ota_write(&job, header, sizeof header) != ESP_ERR_INVALID_STATE)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_prepare(&job, length, digest));
    ESP_ERROR_CHECK(xp_idf_ota_write(&job, header, sizeof header));
    if (xp_idf_ota_verify(&job) != ESP_ERR_INVALID_SIZE)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    ESP_ERROR_CHECK(xp_idf_ota_prepare(&job, length, digest));
    if (xp_idf_ota_write(&job, &invalid, 1) != ESP_ERR_OTA_VALIDATE_FAILED)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    if (stage(&job, length, true, NULL) != ESP_ERR_OTA_VALIDATE_FAILED ||
        xp_idf_ota_activate(&job) != ESP_ERR_INVALID_STATE)
        return false;
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    if (esp_ota_get_boot_partition()->address != run->address)
        return false;
    puts(
        "XP021 cancelled incomplete invalid-write wrong-digest boot=unchanged");
    return true;
}
#endif

static void install(const esp_partition_t* slot) {
    size_t length = (size_t)(next_end - next_image);
    xp_idf_ota job = {0};
    ESP_ERROR_CHECK(stage(&job, length, false, NULL));
    if (job.slot->address != slot->address)
        return;
    ESP_LOGI("ota",
             "native validation passed; remaining stack high-water %u bytes",
             (unsigned)uxTaskGetStackHighWaterMark(NULL));
    ESP_ERROR_CHECK(xp_idf_ota_activate(&job));
    xp_idf_ota second = {0};
    if (xp_idf_ota_activate(&job) != ESP_ERR_INVALID_STATE ||
        xp_idf_ota_prepare(&second, length, job.digest) !=
            ESP_ERR_INVALID_STATE)
        return;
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
    if (!reject_faults(run, length))
        return;
    xp_idf_ota job = {0};
    extern const uint8_t other[] asm("_binary_other_sector_start");
    extern const uint8_t other_end[] asm("_binary_other_sector_end");
    if (other_end - other != 32 + 4096)
        return;
    esp_err_t denied = stage(&job, length, false, other);
    printf("XP021 other-signer=%s boot-slot=%s\n", esp_err_to_name(denied),
           esp_ota_get_boot_partition()->label);
    if (denied != ESP_ERR_OTA_VALIDATE_FAILED ||
        esp_ota_get_boot_partition()->address != run->address)
        return;
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    denied = stage(&job, length - 4096u, false, NULL);
    printf("XP021 no-signature=%s boot-slot=%s\n", esp_err_to_name(denied),
           esp_ota_get_boot_partition()->label);
    if (denied != ESP_ERR_OTA_VALIDATE_FAILED ||
        esp_ota_get_boot_partition()->address != run->address)
        return;
    ESP_ERROR_CHECK(xp_idf_ota_cancel(&job));
    install(next);
#elif XPLAT_STAGE_ready
    if (strcmp(state, "pending") == 0) {
        /* Fixed test self-check: expected slot, native on-flash descriptor and
         * rollback metadata. A product supplies its hardware health checks. */
        esp_app_desc_t desc;
        ESP_ERROR_CHECK(esp_ota_get_partition_description(run, &desc));
        if (strcmp(run->label, "ota_1") != 0 ||
            strcmp(desc.version, "ready") != 0) {
            ESP_ERROR_CHECK(xp_idf_ota_resolve_trial(false));
            return;
        }
        xp_idf_ota premature = {0};
        uint8_t digest[32] = {0};
        if (xp_idf_ota_prepare(&premature, 1, digest) != ESP_ERR_INVALID_STATE)
            return;
        ESP_ERROR_CHECK(xp_idf_ota_resolve_trial(true));
        ESP_ERROR_CHECK(xp_idf_ota_resolve_trial(true));
        printf("XP021 confirmed=%s state=%s\n", run->label, state_name(run));
        install(next);
    } else {
        printf("XP021 settled=%s state=%s rejected=%s state=%s\n", run->label,
               state, next->label, state_name(next));
    }
#else
    if (strcmp(state, "pending") != 0 || !esp_ota_check_rollback_is_possible())
        return;
    /* The second model run ends during this explicit trial window. */
    vTaskDelay(pdMS_TO_TICKS(2000));
    puts("XP021 self-test=failed rollback=requested");
    fflush(stdout);
    ESP_ERROR_CHECK(xp_idf_ota_resolve_trial(false));
#endif
}
