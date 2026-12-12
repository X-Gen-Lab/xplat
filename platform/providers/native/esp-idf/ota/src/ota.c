#include "mbedtls/sha256.h"
#include "sdkconfig.h"
#include "xp_idf_ota.h"
#include <string.h>

/* One serialized updater owns the native API. Keep ownership even after
 * esp_ota_end: another prepare would erase an image awaiting activation. */
static xp_idf_ota* active;

static esp_err_t running_state(const esp_partition_t* running, bool* pending) {
    *pending = false;
    if (!running)
        return ESP_ERR_INVALID_STATE;
    if (running->subtype == ESP_PARTITION_SUBTYPE_APP_FACTORY)
        return ESP_OK;
    esp_ota_img_states_t state;
    esp_err_t status = esp_ota_get_state_partition(running, &state);
    if (status == ESP_ERR_NOT_FOUND) {
        /* Both pinned SDKs also report NOT_FOUND on otadata read failure
         * or missing CRC-valid entries. Only accept an erased initial slot. */
        const esp_partition_t* data = esp_partition_find_first(
            ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_OTA, NULL);
        if (running->subtype != ESP_PARTITION_SUBTYPE_APP_OTA_0 || !data ||
            !data->erase_size || data->size / data->erase_size < 2)
            return ESP_ERR_INVALID_STATE;
        uint8_t block[256];
        for (size_t pos = 0; pos < data->size;) {
            size_t n = data->size - pos;
            if (n > sizeof block)
                n = sizeof block;
            status = esp_partition_read(data, pos, block, n);
            if (status != ESP_OK)
                return status;
            for (size_t i = 0; i < n; ++i)
                if (block[i] != 0xff)
                    return ESP_ERR_INVALID_STATE;
            pos += n;
        }
        return ESP_OK;
    }
    if (status != ESP_OK)
        return status;
    *pending = state == ESP_OTA_IMG_PENDING_VERIFY;
    return *pending || state == ESP_OTA_IMG_VALID ||
                   state == ESP_OTA_IMG_UNDEFINED
               ? ESP_OK
               : ESP_ERR_INVALID_STATE;
}

static esp_err_t can_update(const esp_partition_t* slot) {
    const esp_partition_t* running = esp_ota_get_running_partition();
    const esp_partition_t* boot = esp_ota_get_boot_partition();
    if (!slot || !running || !boot || slot->address == running->address ||
        boot->address != running->address ||
        esp_ota_get_app_partition_count() < 2)
        return ESP_ERR_INVALID_STATE;
    bool pending;
    esp_err_t status = running_state(running, &pending);
    return pending ? ESP_ERR_INVALID_STATE : status;
}

esp_err_t xp_idf_ota_prepare(xp_idf_ota* job, size_t size,
                             const uint8_t sha256[32]) {
    if (!job || !size || !sha256)
        return ESP_ERR_INVALID_ARG;
    if (active || job->phase != XP_IDF_OTA_IDLE)
        return ESP_ERR_INVALID_STATE;
#if !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE
    return ESP_ERR_NOT_SUPPORTED;
#else
    const esp_partition_t* slot = esp_ota_get_next_update_partition(NULL);
    esp_err_t status = can_update(slot);
    if (status != ESP_OK)
        return status;
    if (size > slot->size)
        return ESP_ERR_INVALID_SIZE;
    /* IDF checks pending trials before erase. Clear the entire inactive
     * partition: a shorter retry must never inherit a previously written
     * signing sector beyond its end. Enforce the exact size here instead. */
    job->handle = 0;
    status = esp_ota_begin(slot, OTA_SIZE_UNKNOWN, &job->handle);
    if (status != ESP_OK) {
        /* IDF 5.4.2/5.5.6 allocate and publish a handle before erasing.
         * An erase error leaves that entry live until explicitly aborted. */
        if (job->handle) {
            active = job;
            job->phase = XP_IDF_OTA_CANCELLING;
            esp_err_t cleanup = xp_idf_ota_cancel(job);
            if (cleanup != ESP_OK)
                return cleanup;
        }
        return status;
    }
    active = job;
    job->slot = slot;
    job->size = size;
    job->written = 0;
    memcpy(job->digest, sha256, sizeof job->digest);
    job->phase = XP_IDF_OTA_TRANSFER;
    return ESP_OK;
#endif
}

esp_err_t xp_idf_ota_cancel(xp_idf_ota* job) {
    if (!job || job->phase == XP_IDF_OTA_ACTIVATED)
        return ESP_ERR_INVALID_STATE;
    if (job->phase != XP_IDF_OTA_IDLE && job->phase != XP_IDF_OTA_FAILED &&
        active != job)
        return ESP_ERR_INVALID_STATE;
    if (job->phase == XP_IDF_OTA_TRANSFER ||
        job->phase == XP_IDF_OTA_CANCELLING) {
        job->phase = XP_IDF_OTA_CANCELLING;
        esp_err_t status = esp_ota_abort(job->handle);
        if (status != ESP_OK)
            return status;
    }
    if (active == job)
        active = NULL;
    *job = (xp_idf_ota){0};
    return ESP_OK;
}

static esp_err_t abort_transfer(xp_idf_ota* job, esp_err_t reason) {
    esp_err_t cleanup = xp_idf_ota_cancel(job);
    if (cleanup != ESP_OK)
        return cleanup;
    job->phase = XP_IDF_OTA_FAILED;
    return reason;
}

esp_err_t xp_idf_ota_write(xp_idf_ota* job, const void* data, size_t size) {
    if (!job || active != job || job->phase != XP_IDF_OTA_TRANSFER)
        return ESP_ERR_INVALID_STATE;
    if (!data || !size)
        return abort_transfer(job, ESP_ERR_INVALID_ARG);
    if (size > job->size - job->written)
        return abort_transfer(job, ESP_ERR_INVALID_SIZE);
    esp_err_t status = esp_ota_write(job->handle, data, size);
    if (status != ESP_OK)
        return abort_transfer(job, status);
    job->written += size;
    return ESP_OK;
}

/* esp_partition_get_sha256() on an app returns an image digest, which may
 * exclude trailing bytes. The delivery contract covers the entire file. */
static esp_err_t check_flash(const xp_idf_ota* job) {
    mbedtls_sha256_context hash;
    uint8_t data[512], digest[32];
    mbedtls_sha256_init(&hash);
    esp_err_t result = mbedtls_sha256_starts(&hash, 0) ? ESP_FAIL : ESP_OK;
    for (size_t pos = 0; result == ESP_OK && pos < job->size;) {
        size_t length = job->size - pos;
        if (length > sizeof data)
            length = sizeof data;
        result = esp_partition_read(job->slot, pos, data, length);
        if (result == ESP_OK && mbedtls_sha256_update(&hash, data, length))
            result = ESP_FAIL;
        pos += length;
    }
    if (result == ESP_OK && mbedtls_sha256_finish(&hash, digest))
        result = ESP_FAIL;
    mbedtls_sha256_free(&hash);
    if (result == ESP_OK && memcmp(digest, job->digest, sizeof digest))
        return ESP_ERR_OTA_VALIDATE_FAILED;
    return result;
}

esp_err_t xp_idf_ota_verify(xp_idf_ota* job) {
    if (!job || active != job || job->phase != XP_IDF_OTA_TRANSFER)
        return ESP_ERR_INVALID_STATE;
    if (job->written != job->size)
        return abort_transfer(job, ESP_ERR_INVALID_SIZE);
    /* esp_ota_end consumes the handle even on a signature failure. */
    job->phase = XP_IDF_OTA_FAILED;
    esp_err_t status = esp_ota_end(job->handle);
    job->handle = 0;
    if (status == ESP_OK)
        status = check_flash(job);
    if (status == ESP_OK)
        job->phase = XP_IDF_OTA_VERIFIED;
    else
        active = NULL;
    return status;
}

esp_err_t xp_idf_ota_activate(xp_idf_ota* job) {
    if (!job || active != job || job->phase != XP_IDF_OTA_VERIFIED)
        return ESP_ERR_INVALID_STATE;
    esp_err_t status = can_update(job->slot);
    if (status == ESP_OK)
        status = check_flash(job);
    if (status == ESP_OK)
        status = esp_ota_set_boot_partition(job->slot);
    active = NULL;
    job->phase = status == ESP_OK ? XP_IDF_OTA_ACTIVATED : XP_IDF_OTA_FAILED;
    return status;
}

esp_err_t xp_idf_ota_resolve_trial(bool healthy) {
    bool pending;
    esp_err_t status = running_state(esp_ota_get_running_partition(), &pending);
    if (status != ESP_OK || !pending)
        return status;
    if (healthy)
        return esp_ota_mark_app_valid_cancel_rollback();
    if (!esp_ota_check_rollback_is_possible())
        return ESP_ERR_OTA_ROLLBACK_FAILED;
    return esp_ota_mark_app_invalid_rollback_and_reboot();
}
