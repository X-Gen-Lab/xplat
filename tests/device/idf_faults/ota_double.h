#ifndef XP_TEST_OTA_DOUBLE_H
#define XP_TEST_OTA_DOUBLE_H
#include "common.h"

#define CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE 1
#define OTA_SIZE_UNKNOWN                      UINT32_MAX
typedef unsigned esp_ota_handle_t;
typedef struct {
    unsigned address, size, subtype, erase_size;
} esp_partition_t;
enum {
    ESP_PARTITION_TYPE_DATA,
    ESP_PARTITION_SUBTYPE_DATA_OTA,
    ESP_PARTITION_SUBTYPE_APP_FACTORY,
    ESP_PARTITION_SUBTYPE_APP_OTA_0
};
typedef enum {
    ESP_OTA_IMG_VALID,
    ESP_OTA_IMG_UNDEFINED,
    ESP_OTA_IMG_PENDING_VERIFY,
    ESP_OTA_IMG_INVALID,
} esp_ota_img_states_t;
const esp_partition_t* esp_partition_find_first(unsigned type, unsigned subtype,
                                                const char* name);
const esp_partition_t* esp_ota_get_running_partition(void);
const esp_partition_t* esp_ota_get_boot_partition(void);
const esp_partition_t*
esp_ota_get_next_update_partition(const esp_partition_t* after);
unsigned esp_ota_get_app_partition_count(void);
esp_err_t esp_ota_begin(const esp_partition_t*, size_t, esp_ota_handle_t*);
esp_err_t esp_ota_abort(esp_ota_handle_t);
esp_err_t esp_ota_write(esp_ota_handle_t, const void*, size_t);
esp_err_t esp_ota_end(esp_ota_handle_t);
esp_err_t esp_ota_set_boot_partition(const esp_partition_t*);
esp_err_t esp_partition_read(const esp_partition_t*, size_t, void*, size_t);
esp_err_t esp_ota_get_state_partition(const esp_partition_t*,
                                      esp_ota_img_states_t*);
esp_err_t esp_ota_mark_app_valid_cancel_rollback(void);
bool esp_ota_check_rollback_is_possible(void);
esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot(void);

typedef struct {
    uint8_t checksum;
} mbedtls_sha256_context;
void mbedtls_sha256_init(mbedtls_sha256_context*);
int mbedtls_sha256_starts(mbedtls_sha256_context*, int);
int mbedtls_sha256_update(mbedtls_sha256_context*, const uint8_t*, size_t);
int mbedtls_sha256_finish(mbedtls_sha256_context*, uint8_t*);
void mbedtls_sha256_free(mbedtls_sha256_context*);
#endif
