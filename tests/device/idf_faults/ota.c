#include "xp_idf_ota.h"
#include <string.h>

static const esp_partition_t running = {0x10000, 4096,
                                        ESP_PARTITION_SUBTYPE_APP_OTA_0, 4096};
static const esp_partition_t slot = {0x20000, 4096,
                                     ESP_PARTITION_SUBTYPE_APP_OTA_0 + 1, 4096};
static const esp_partition_t metadata = {0xe000, 8192,
                                         ESP_PARTITION_SUBTYPE_DATA_OTA, 4096};
static const esp_partition_t* boot = &running;
static esp_ota_img_states_t state = ESP_OTA_IMG_VALID;
static uint8_t flash[4096], otadata[8192];
static unsigned handles, writes, closes, begins, confirms, rollbacks;
static bool no_memory, erase_error, close_error, write_error, read_error,
    switch_error;
static bool no_state, no_metadata, recovery_available;

const esp_partition_t* esp_partition_find_first(unsigned type, unsigned subtype,
                                                const char* name) {
    assert(type == ESP_PARTITION_TYPE_DATA &&
           subtype == ESP_PARTITION_SUBTYPE_DATA_OTA && !name);
    return no_metadata ? NULL : &metadata;
}
const esp_partition_t* esp_ota_get_running_partition(void) {
    return &running;
}
const esp_partition_t* esp_ota_get_boot_partition(void) {
    return boot;
}
const esp_partition_t*
esp_ota_get_next_update_partition(const esp_partition_t* after) {
    assert(!after);
    return &slot;
}
unsigned esp_ota_get_app_partition_count(void) {
    return 2;
}
esp_err_t esp_ota_begin(const esp_partition_t* target, size_t size,
                        esp_ota_handle_t* handle) {
    assert(target == &slot && size == OTA_SIZE_UNKNOWN && !handles);
    ++begins;
    if (no_memory)
        return ESP_ERR_NO_MEM;
    /* IDF 5.4.2 and 5.5.6 publish the handle before erasing. */
    *handle = ++handles;
    return erase_error ? ESP_FAIL : ESP_OK;
}
esp_err_t esp_ota_abort(esp_ota_handle_t handle) {
    assert(handle && handle == handles);
    ++closes;
    if (close_error)
        return ESP_ERR_TIMEOUT;
    --handles;
    return ESP_OK;
}
esp_err_t esp_ota_write(esp_ota_handle_t handle, const void* src, size_t size) {
    assert(handle && handle == handles && size <= sizeof flash);
    ++writes;
    if (write_error)
        return ESP_FAIL;
    memcpy(flash, src, size);
    return ESP_OK;
}
esp_err_t esp_ota_end(esp_ota_handle_t handle) {
    assert(handle && handle == handles);
    --handles;
    return ESP_OK;
}
esp_err_t esp_ota_set_boot_partition(const esp_partition_t* target) {
    assert(target == &slot && !handles);
    if (switch_error)
        return ESP_FAIL;
    boot = target;
    return ESP_OK;
}
esp_err_t esp_partition_read(const esp_partition_t* part, size_t offset,
                             void* dst, size_t size) {
    assert((part == &metadata || part == &slot) && offset + size <= part->size);
    if (read_error)
        return ESP_FAIL;
    memcpy(dst, (part == &metadata ? otadata : flash) + offset, size);
    return ESP_OK;
}
esp_err_t esp_ota_get_state_partition(const esp_partition_t* part,
                                      esp_ota_img_states_t* out) {
    assert(part == &running);
    *out = state;
    return no_state ? ESP_ERR_NOT_FOUND : ESP_OK;
}
esp_err_t esp_ota_mark_app_valid_cancel_rollback(void) {
    ++confirms;
    return ESP_FAIL;
}
bool esp_ota_check_rollback_is_possible(void) {
    return recovery_available;
}
esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot(void) {
    ++rollbacks;
    return ESP_FAIL;
}

/* Only exercise mismatch and retry branches here. The model separately
 * verifies the full file with native SHA-256 and native signed updates. */
void mbedtls_sha256_init(mbedtls_sha256_context* ctx) {
    ctx->checksum = 0;
}
int mbedtls_sha256_starts(mbedtls_sha256_context* ctx, int short_hash) {
    assert(ctx && !short_hash);
    return 0;
}
int mbedtls_sha256_update(mbedtls_sha256_context* ctx, const uint8_t* data,
                          size_t size) {
    while (size--)
        ctx->checksum += *data++;
    return 0;
}
int mbedtls_sha256_finish(mbedtls_sha256_context* ctx, uint8_t* result) {
    memset(result, ctx->checksum, 32);
    return 0;
}
void mbedtls_sha256_free(mbedtls_sha256_context* ctx) {
    ctx->checksum = 0;
}

static const uint8_t bytes[513] = {1, 2, 3};
static uint8_t digest[32];
static xp_idf_ota job, other;
static esp_err_t prepare(xp_idf_ota* target) {
    return xp_idf_ota_prepare(target, sizeof bytes, digest);
}
static esp_err_t transfer(void) {
    assert(prepare(&job) == ESP_OK);
    assert(xp_idf_ota_write(&job, bytes, sizeof bytes) == ESP_OK);
    return xp_idf_ota_verify(&job);
}
int main(void) {
    memset(digest, 6, sizeof digest);
    no_memory = true;
    assert(prepare(&job) == ESP_ERR_NO_MEM && !handles && !closes);
    no_memory = false;
    erase_error = true;
    assert(prepare(&job) == ESP_FAIL);
    assert(handles == 0 && closes == 1);
    close_error = true;
    assert(prepare(&job) == ESP_ERR_TIMEOUT && handles == 1);
    assert(prepare(&other) == ESP_ERR_INVALID_STATE);
    close_error = erase_error = false;
    assert(xp_idf_ota_cancel(&job) == ESP_OK && !handles);

    assert(prepare(&job) == ESP_OK);
    assert(prepare(&other) == ESP_ERR_INVALID_STATE);
    xp_idf_ota copy = job;
    assert(xp_idf_ota_cancel(&copy) == ESP_ERR_INVALID_STATE);
    write_error = close_error = true;
    assert(xp_idf_ota_write(&job, bytes, sizeof bytes) == ESP_ERR_TIMEOUT);
    write_error = close_error = false;
    assert(xp_idf_ota_write(&job, bytes, sizeof bytes) ==
               ESP_ERR_INVALID_STATE &&
           writes == 1);
    assert(xp_idf_ota_verify(&job) == ESP_ERR_INVALID_STATE);
    assert(xp_idf_ota_cancel(&job) == ESP_OK && !handles);
    assert(prepare(&job) == ESP_OK);
    assert(xp_idf_ota_write(&job, bytes, sizeof bytes + 1) ==
               ESP_ERR_INVALID_SIZE &&
           !handles);
    assert(xp_idf_ota_cancel(&job) == ESP_OK);

    read_error = true;
    assert(transfer() == ESP_FAIL && !handles);
    read_error = false;
    assert(xp_idf_ota_cancel(&job) == ESP_OK);
    assert(transfer() == ESP_OK && !handles);
    assert(prepare(&other) == ESP_ERR_INVALID_STATE);
    flash[512] ^= 1;
    assert(xp_idf_ota_activate(&job) == ESP_ERR_OTA_VALIDATE_FAILED &&
           boot == &running);
    assert(xp_idf_ota_cancel(&job) == ESP_OK);
    assert(transfer() == ESP_OK);
    switch_error = true;
    assert(xp_idf_ota_activate(&job) == ESP_FAIL && boot == &running);
    switch_error = false;
    assert(xp_idf_ota_cancel(&job) == ESP_OK);

    no_state = no_metadata = true;
    assert(xp_idf_ota_resolve_trial(true) != ESP_OK);
    no_metadata = false;
    memset(otadata, 0xff, sizeof otadata);
    assert(xp_idf_ota_resolve_trial(false) == ESP_OK);
    read_error = true;
    assert(xp_idf_ota_resolve_trial(true) == ESP_FAIL);
    read_error = false;
    otadata[sizeof otadata - 1] = 0;
    unsigned saved = begins;
    assert(xp_idf_ota_resolve_trial(true) != ESP_OK && prepare(&job) != ESP_OK);
    no_state = false;
    state = ESP_OTA_IMG_INVALID;
    assert(xp_idf_ota_resolve_trial(true) != ESP_OK && prepare(&job) != ESP_OK);
    state = ESP_OTA_IMG_PENDING_VERIFY;
    assert(prepare(&job) == ESP_ERR_INVALID_STATE && begins == saved);
    assert(xp_idf_ota_resolve_trial(true) == ESP_FAIL && confirms == 1);
    assert(xp_idf_ota_resolve_trial(false) == ESP_ERR_OTA_ROLLBACK_FAILED &&
           !rollbacks);
    recovery_available = true;
    assert(xp_idf_ota_resolve_trial(false) == ESP_FAIL && rollbacks == 1);
    state = ESP_OTA_IMG_VALID;
    assert(transfer() == ESP_OK && xp_idf_ota_activate(&job) == ESP_OK);
    assert(boot == &slot && !handles);
    assert(prepare(&other) == ESP_ERR_INVALID_STATE);
    assert(xp_idf_ota_activate(&job) == ESP_ERR_INVALID_STATE);
    return 0;
}
