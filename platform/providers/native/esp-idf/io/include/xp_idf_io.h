#ifndef XP_IDF_IO_H
#define XP_IDF_IO_H

#include "esp_err.h"
#include "rt_status.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** \file xp_idf_io.h
 * Immutable generated bindings. The product initializes and releases on one
 * pinned task, serializes each instance's I/O, joins workers before release,
 * and keeps each binding alive for the whole lifetime. No ISR calls. Borrowed
 * buffers are released on return, including on SPI timeout.
 */
typedef struct {
    uint32_t selector, tx, rx, baudrate;
} xp_idf_uart;
typedef struct {
    uint32_t io, output;
} xp_idf_gpio;
typedef struct {
    uint32_t selector, sda, scl, frequency_hz;
} xp_idf_i2c;
typedef struct {
    uint32_t selector, mosi, miso, sclk, cs, frequency_hz;
} xp_idf_spi;
typedef struct {
    uint32_t selector, out, frequency_hz;
} xp_idf_pwm;

/** \brief Resolver startup hooks. Return 1 only for a newly ready device.
 * After failure inspect xp_idf_io_error() and call xp_idf_io_release_all()
 * to roll back previously initialized instances.
 */
int xp_idf_uart_init(const xp_idf_uart* binding);
int xp_idf_gpio_init(const xp_idf_gpio* binding);
int xp_idf_i2c_init(const xp_idf_i2c* binding);
int xp_idf_spi_init(const xp_idf_spi* binding);
int xp_idf_pwm_init(const xp_idf_pwm* binding);
esp_err_t xp_idf_io_error(void);
/** \brief Unwind in reverse order. Retain ownership on native cleanup
 * failure or a pending SPI transaction. Retry after it finishes. No new
 * instances may start while this unwind is pending.
 */
esp_err_t xp_idf_io_release_all(void);

/** \brief Nonblocking stream callbacks. The pointer must identify the exact
 * xp_idf_uart binding. An accepted byte can still be in the TX FIFO.
 */
rt_io xp_idf_uart_read(const void* binding, uint8_t* octet);
rt_io xp_idf_uart_write(const void* binding, uint8_t octet);
/** \brief Set or sample the corresponding output or input. */
esp_err_t xp_idf_gpio_write(const xp_idf_gpio* binding, int high);
esp_err_t xp_idf_gpio_read(const xp_idf_gpio* binding, int* high);
/** \brief One synchronous write, read or write/repeated-START/read.
 * Address is an unshifted 7-bit unicast address, timeout is positive in ms.
 */
esp_err_t xp_idf_i2c_transfer(const xp_idf_i2c* binding, uint8_t address,
                              const uint8_t* tx, size_t sent, uint8_t* rx,
                              size_t received, uint16_t timeout_ms);
/** \brief Mode 0, full-duplex register transfer of 1..4 bytes. A result
 * timeout leaves the queued transaction pending. Reap or discard with
 * finish() before submitting again. If queueing itself timed out, finish()
 * returns ESP_ERR_INVALID_STATE because no transaction is pending.
 * Zero polls and positive waits round up to ticks. No DMA or references to
 * caller buffers survive.
 */
esp_err_t xp_idf_spi_transfer(const xp_idf_spi* binding, const uint8_t* tx,
                              uint8_t* rx, size_t size, uint16_t timeout_ms);
esp_err_t xp_idf_spi_finish(const xp_idf_spi* binding, uint8_t* rx,
                            size_t capacity, uint16_t timeout_ms);
/** \brief LEDC low-speed, 8-bit duty, one exclusive timer per channel. */
esp_err_t xp_idf_pwm_write(const xp_idf_pwm* binding, uint8_t duty);
#ifdef __cplusplus
}
#endif
#endif
