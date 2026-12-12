#include "update.h"
#include "esp_app_desc.h"
#include "mbedtls/sha256.h"
#include "nvs.h"
#include "xp_idf_ota.h"
#include <stdio.h>
#include <string.h>

enum { RELEASE_SIZE = 38, DIGEST_OFFSET = 6, STAGING = 0x40 };

/* No serial or network request can supply a digest or select a partition.
 * Validate the staged bytes before erasing an inactive application. */
static esp_err_t transfer(const esp_partition_t* source, size_t size,
                          const uint8_t* expected, xp_idf_ota* job) {
    uint8_t block[2048], digest[32];
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    esp_err_t result = mbedtls_sha256_starts(&sha, 0) ? ESP_FAIL : ESP_OK;
    for (size_t offset = 0; result == ESP_OK && offset < size;) {
        size_t chunk = size - offset;
        if (chunk > sizeof block)
            chunk = sizeof block;
        result = esp_partition_read(source, offset, block, chunk);
        if (result == ESP_OK && mbedtls_sha256_update(&sha, block, chunk))
            result = ESP_FAIL;
        offset += chunk;
    }
    if (result == ESP_OK && mbedtls_sha256_finish(&sha, digest))
        result = ESP_FAIL;
    mbedtls_sha256_free(&sha);
    if (result != ESP_OK)
        return result;
    if (memcmp(digest, expected, sizeof digest))
        return ESP_ERR_OTA_VALIDATE_FAILED;
    result = xp_idf_ota_prepare(job, size, expected);
    for (size_t offset = 0; result == ESP_OK && offset < size;) {
        size_t chunk = size - offset;
        if (chunk > sizeof block)
            chunk = sizeof block;
        result = esp_partition_read(source, offset, block, chunk);
        if (result == ESP_OK)
            result = xp_idf_ota_write(job, block, chunk);
        offset += chunk;
    }
    if (result == ESP_OK)
        result = xp_idf_ota_verify(job);
    return result;
}

esp_err_t robot_update_staged(void) {
    static xp_idf_ota job;
    uint8_t record[RELEASE_SIZE];
    size_t used = sizeof record;
    nvs_handle_t store;
    esp_err_t status = nvs_open("xplat-robot", NVS_READWRITE, &store);
    if (status != ESP_OK)
        return status;
    nvs_type_t type;
    status = nvs_find_key(store, "release", &type);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        nvs_close(store);
        return ESP_OK;
    }
    if (status == ESP_OK)
        status = type == NVS_TYPE_BLOB
                     ? nvs_get_blob(store, "release", record, &used)
                     : ESP_ERR_NVS_TYPE_MISMATCH;
    if (status == ESP_OK && used != sizeof record)
        status = ESP_ERR_INVALID_SIZE;
    if (status == ESP_OK && (record[0] != 'U' || record[1] != 1))
        status = ESP_ERR_INVALID_VERSION;
    /* Commit consumption before flash activity. An interruption requires a
     * fresh administrative approval instead of an automatic retry loop. */
    if (status == ESP_OK)
        status = nvs_erase_key(store, "release");
    if (status == ESP_OK)
        status = nvs_commit(store);
    nvs_close(store);
    if (status != ESP_OK)
        return status;

    const esp_partition_t* candidate = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, (esp_partition_subtype_t)STAGING, "candidate");
    const esp_partition_t* next = esp_ota_get_next_update_partition(NULL);
    if (!candidate || !next)
        return ESP_ERR_NOT_FOUND;
    size_t length = 0;
    for (size_t i = 2; i < DIGEST_OFFSET; ++i)
        length = (length << 8) | record[i];
    if (!length || length > candidate->size || length > next->size)
        return ESP_ERR_INVALID_SIZE;
    status = transfer(candidate, length, record + DIGEST_OFFSET, &job);
    esp_app_desc_t description;
    if (status == ESP_OK)
        status = esp_ota_get_partition_description(next, &description);
    if (status == ESP_OK &&
        memcmp(esp_app_get_description()->project_name,
               description.project_name, sizeof description.project_name))
        status = ESP_ERR_OTA_VALIDATE_FAILED;
    if (status == ESP_OK)
        status = xp_idf_ota_activate(&job);
    if (status != ESP_OK) {
        esp_err_t cleanup = xp_idf_ota_cancel(&job);
        if (cleanup != ESP_OK)
            cleanup = xp_idf_ota_cancel(&job);
        return cleanup != ESP_OK ? cleanup : status;
    }
    printf("OTA verified next=%s bytes=%u\n", next->label, (unsigned)length);
    return ESP_OK;
}
