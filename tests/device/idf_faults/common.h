#ifndef XP_TEST_IDF_COMMON_H
#define XP_TEST_IDF_COMMON_H

#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef int esp_err_t;
enum {
    ESP_OK,
    ESP_FAIL,
    ESP_ERR_INVALID_ARG,
    ESP_ERR_INVALID_STATE,
    ESP_ERR_INVALID_SIZE,
    ESP_ERR_NOT_FOUND,
    ESP_ERR_TIMEOUT,
    ESP_ERR_NO_MEM,
    ESP_ERR_NOT_SUPPORTED,
    ESP_ERR_OTA_VALIDATE_FAILED,
    ESP_ERR_OTA_ROLLBACK_FAILED
};
#endif
