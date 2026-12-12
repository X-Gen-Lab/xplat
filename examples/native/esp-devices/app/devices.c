#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "xp_devices.h"
#include "xp_idf_instrument.h"
#include <stdio.h>

static bool serial(const xp_idf_uart* tx, const xp_idf_uart* rx, uint8_t test) {
    if (xp_idf_uart_write(tx, test) != RT_OK)
        return false;
    int64_t end = esp_timer_get_time() + 100000;
    do {
        uint8_t byte;
        rt_io result = xp_idf_uart_read(rx, &byte);
        if (result != RT_WAIT)
            return result == RT_OK && byte == test;
        vTaskDelay(1);
    } while (esp_timer_get_time() < end);
    return false;
}

static bool imu(const xp_idf_i2c* port) {
    /* MPU-6050 WHO_AM_I, address AD0 low. */
    uint8_t reg = 0x75, value;
    return xp_idf_i2c_transfer(port, 0x68, &reg, 1, &value, 1, 100) == ESP_OK &&
           value == 0x68;
}

static bool accelerometer(const xp_idf_spi* port) {
    /* LIS3DH read bit + WHO_AM_I register, mode zero. */
    uint8_t command[2] = {0x8f, 0}, reply[2];
    return xp_idf_spi_transfer(port, command, reply, 2, 100) == ESP_OK &&
           reply[1] == 0x33;
}

static bool exercise(void) {
    if (!xp_devices_init() || xp_idf_uart_init(&xp_port_diagnostic_io_host) ||
        xp_idf_io_error() != ESP_ERR_INVALID_STATE)
        return false;
    uint8_t dummy;
    if (xp_idf_i2c_transfer(&xp_port_diagnostic_io_left, 0, NULL, 0, &dummy, 1,
                            100) != ESP_ERR_INVALID_ARG ||
        xp_idf_spi_transfer(&xp_port_diagnostic_io_front, NULL, &dummy, 1,
                            100) != ESP_ERR_INVALID_ARG)
        return false;
    for (int level = 1; level >= 0; --level) {
        int observed;
        if (xp_idf_gpio_write(&xp_port_diagnostic_io_strobe, level) != ESP_OK ||
            xp_idf_gpio_read(&xp_port_diagnostic_io_sense, &observed) !=
                ESP_OK ||
            observed != level ||
            xp_idf_pwm_write(&xp_port_diagnostic_io_indicator,
                             level ? 128 : 0) != ESP_OK)
            return false;
    }
    return serial(&xp_port_diagnostic_io_host, &xp_port_diagnostic_io_peer,
                  0xa5) &&
           serial(&xp_port_diagnostic_io_peer, &xp_port_diagnostic_io_host,
                  0x5a) &&
           imu(&xp_port_diagnostic_io_left) &&
           imu(&xp_port_diagnostic_io_right) &&
           accelerometer(&xp_port_diagnostic_io_front) &&
           accelerometer(&xp_port_diagnostic_io_back);
}

void app_main(void) {
    for (int pass = 0; pass < 2; ++pass) {
        bool ok = exercise();
        esp_err_t cleanup = xp_idf_io_release_all();
        if (!ok || cleanup != ESP_OK ||
            xp_idf_uart_write(&xp_port_diagnostic_io_host, 0) != RT_FAULT) {
            printf("XPLAT device exercise failed pass=%d cleanup=%s\n", pass,
                   esp_err_to_name(cleanup));
            return;
        }
    }
    /* Reuse the same exclusive, now released signal pair for native
     * measurements. No bus driver owns these pins during this phase. */
    xp_idf_observation observed;
    esp_err_t status =
        xp_idf_instrument(xp_port_diagnostic_io_strobe.io,
                          xp_port_diagnostic_io_sense.io, &observed);
    if (status != ESP_OK) {
        printf("XPLAT native measurement failed %s\n", esp_err_to_name(status));
        return;
    }
    printf("XPLAT PASS dual buses reset=%u adc=%d edges=%d period_us=%u "
           "elapsed_us=%llu echo=%x image=",
           (unsigned)observed.reset_reason, observed.adc_raw, observed.edges,
           (unsigned)observed.period_us,
           (unsigned long long)observed.elapsed_us, observed.can_echo);
    for (size_t i = 0; i < sizeof observed.application_sha256; ++i)
        printf("%02x", observed.application_sha256[i]);
    puts("");
}
