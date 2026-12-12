#ifndef XP_TEST_IO_DOUBLE_H
#define XP_TEST_IO_DOUBLE_H
#include "common.h"

#define SOC_GPIO_PIN_COUNT            49
#define SOC_UART_HP_NUM               3
#define SOC_LEDC_TIMER_NUM            4
#define SOC_HP_I2C_NUM                2
#define SOC_SPI_PERIPH_NUM            3
#define GPIO_IS_VALID_GPIO(io)        ((io) >= 0 && (io) < SOC_GPIO_PIN_COUNT)
#define GPIO_IS_VALID_OUTPUT_GPIO(io) (GPIO_IS_VALID_GPIO(io) && (io) != 46)
#define configTICK_RATE_HZ            100
#define pdMS_TO_TICKS(ms)             ((ms)*configTICK_RATE_HZ / 1000u)
typedef uint32_t TickType_t;
enum {
    GPIO_MODE_OUTPUT,
    GPIO_MODE_INPUT,
    UART_DATA_8_BITS,
    UART_PARITY_DISABLE,
    UART_STOP_BITS_1,
    UART_HW_FLOWCTRL_DISABLE,
    UART_SCLK_DEFAULT,
    UART_PIN_NO_CHANGE = -1,
    I2C_CLK_SRC_DEFAULT,
    I2C_ADDR_BIT_LEN_7,
    LEDC_LOW_SPEED_MODE,
    LEDC_TIMER_8_BIT,
    LEDC_AUTO_CLK,
    SPI2_HOST = 1,
    SPI_TRANS_USE_TXDATA = 1,
    SPI_TRANS_USE_RXDATA = 2,
    SPI_DMA_DISABLED = 0
};
typedef struct {
    uint64_t pin_bit_mask;
    unsigned mode;
} gpio_config_t;
typedef struct {
    int baud_rate, data_bits, parity, stop_bits, flow_ctrl, source_clk;
} uart_config_t;
typedef struct {
    unsigned i2c_port, sda_io_num, scl_io_num, clk_source, glitch_ignore_cnt;
} i2c_master_bus_config_t;
typedef struct {
    unsigned dev_addr_length, device_address, scl_speed_hz;
} i2c_device_config_t;
typedef unsigned* i2c_master_bus_handle_t;
typedef unsigned* i2c_master_dev_handle_t;
typedef unsigned* spi_device_handle_t;
typedef struct {
    int mosi_io_num, miso_io_num, sclk_io_num, quadwp_io_num, quadhd_io_num;
} spi_bus_config_t;
typedef struct {
    unsigned clock_speed_hz, spics_io_num, queue_size;
} spi_device_interface_config_t;
typedef struct {
    unsigned flags, length;
    uint8_t tx_data[4], rx_data[4];
} spi_transaction_t;
typedef struct {
    unsigned speed_mode, timer_num, duty_resolution, freq_hz, clk_cfg;
    bool deconfigure;
} ledc_timer_config_t;
typedef struct {
    unsigned gpio_num, speed_mode, channel, timer_sel;
} ledc_channel_config_t;

esp_err_t gpio_reset_pin(unsigned);
esp_err_t gpio_set_level(unsigned, unsigned);
int gpio_get_level(unsigned);
esp_err_t gpio_config(const gpio_config_t*);
esp_err_t uart_wait_tx_done(unsigned, TickType_t);
esp_err_t uart_driver_delete(unsigned);
esp_err_t uart_driver_install(unsigned, int, int, int, void*, int);
esp_err_t uart_param_config(unsigned, const uart_config_t*);
esp_err_t uart_set_pin(unsigned, int, int, int, int);
int uart_read_bytes(unsigned, void*, size_t, TickType_t);
int uart_tx_chars(unsigned, const char*, size_t);
esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t*,
                             i2c_master_bus_handle_t*);
esp_err_t i2c_del_master_bus(i2c_master_bus_handle_t);
esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t,
                                    const i2c_device_config_t*,
                                    i2c_master_dev_handle_t*);
esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t);
esp_err_t i2c_master_transmit_receive(i2c_master_dev_handle_t, const uint8_t*,
                                      size_t, uint8_t*, size_t, int);
esp_err_t i2c_master_transmit(i2c_master_dev_handle_t, const uint8_t*, size_t,
                              int);
esp_err_t i2c_master_receive(i2c_master_dev_handle_t, uint8_t*, size_t, int);
esp_err_t spi_bus_initialize(unsigned, const spi_bus_config_t*, int);
esp_err_t spi_bus_add_device(unsigned, const spi_device_interface_config_t*,
                             spi_device_handle_t*);
esp_err_t spi_bus_remove_device(spi_device_handle_t);
esp_err_t spi_bus_free(unsigned);
esp_err_t spi_device_queue_trans(spi_device_handle_t, spi_transaction_t*,
                                 TickType_t);
esp_err_t spi_device_get_trans_result(spi_device_handle_t, spi_transaction_t**,
                                      TickType_t);
esp_err_t ledc_timer_pause(unsigned, unsigned);
esp_err_t ledc_timer_config(const ledc_timer_config_t*);
esp_err_t ledc_channel_config(const ledc_channel_config_t*);
esp_err_t ledc_stop(unsigned, unsigned, unsigned);
esp_err_t ledc_set_duty_and_update(unsigned, unsigned, unsigned, unsigned);
#endif
