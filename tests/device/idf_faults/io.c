#include "xp_idf_io.h"
#include <string.h>

static bool install_error, param_error, reset_error, tx_error;
static int count;
static unsigned deletes, resets, serial;
esp_err_t gpio_reset_pin(unsigned pin) {
    assert(pin < SOC_GPIO_PIN_COUNT);
    ++resets;
    return reset_error ? ESP_FAIL : ESP_OK;
}
esp_err_t gpio_set_level(unsigned pin, unsigned level) {
    assert(pin == 1 && level < 2);
    return ESP_OK;
}
int gpio_get_level(unsigned pin) {
    assert(pin == 2);
    return 1;
}
esp_err_t gpio_config(const gpio_config_t* conf) {
    assert(conf->pin_bit_mask == (conf->mode == GPIO_MODE_OUTPUT ? 2u : 4u));
    return ESP_OK;
}
esp_err_t uart_wait_tx_done(unsigned id, TickType_t ticks) {
    assert(id == 1 && serial && ticks == pdMS_TO_TICKS(100));
    return tx_error ? ESP_ERR_TIMEOUT : ESP_OK;
}
esp_err_t uart_driver_delete(unsigned id) {
    assert(id == 1 && serial);
    ++deletes;
    --serial;
    return ESP_OK;
}
esp_err_t uart_driver_install(unsigned id, int rx, int tx, int n, void* q,
                              int flags) {
    assert(id == 1 && rx > 0 && !tx && !n && !q && !flags && !serial);
    if (install_error)
        return ESP_ERR_INVALID_STATE;
    ++serial;
    return ESP_OK;
}
esp_err_t uart_param_config(unsigned id, const uart_config_t* conf) {
    assert(id == 1 && serial && conf->baud_rate == 115200);
    return param_error ? ESP_FAIL : ESP_OK;
}
esp_err_t uart_set_pin(unsigned id, int tx, int rx, int rts, int cts) {
    assert(id == 1 && serial && tx == 17 && rx == 18 && rts == -1 && cts == -1);
    return ESP_OK;
}
int uart_read_bytes(unsigned id, void* data, size_t n, TickType_t ticks) {
    assert(id == 1 && serial && n == 1 && !ticks);
    if (count == 1)
        *(uint8_t*)data = 0x55;
    return count;
}
int uart_tx_chars(unsigned id, const char* src, size_t n) {
    assert(id == 1 && serial && n == 1 && *src == 0x55);
    return count;
}
static unsigned bus, device;
static bool remove_error;
esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t* conf,
                             i2c_master_bus_handle_t* result) {
    assert(!bus && conf->i2c_port == 0 && conf->sda_io_num == 4 &&
           conf->scl_io_num == 5);
    ++bus;
    *result = &bus;
    return ESP_OK;
}
esp_err_t i2c_del_master_bus(i2c_master_bus_handle_t owner) {
    assert(owner == &bus && bus && !device);
    --bus;
    return ESP_OK;
}
esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t owner,
                                    const i2c_device_config_t* conf,
                                    i2c_master_dev_handle_t* result) {
    assert(owner == &bus && bus && !device && conf->device_address == 0x68 &&
           conf->scl_speed_hz == 100000);
    *result = &device;
    ++device;
    return ESP_OK;
}
esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t dev) {
    assert(dev == &device && bus && device);
    if (remove_error)
        return ESP_FAIL;
    --device;
    return ESP_OK;
}
esp_err_t i2c_master_transmit(i2c_master_dev_handle_t dev, const uint8_t* tx,
                              size_t sent, int timeout) {
    assert(dev == &device && device && *tx == 0x75 && sent == 1 &&
           timeout == 100);
    return ESP_OK;
}
esp_err_t i2c_master_receive(i2c_master_dev_handle_t dev, uint8_t* rx,
                             size_t received, int timeout) {
    assert(dev == &device && device && received == 1 && timeout == 100);
    *rx = 0x68;
    return ESP_OK;
}
esp_err_t i2c_master_transmit_receive(i2c_master_dev_handle_t dev,
                                      const uint8_t* tx, size_t sent,
                                      uint8_t* rx, size_t received,
                                      int timeout) {
    assert(i2c_master_transmit(dev, tx, sent, timeout) == ESP_OK);
    return i2c_master_receive(dev, rx, received, timeout);
}

static unsigned host, chip, submissions;
static bool add_error, queue_full, busy;
static spi_transaction_t* queued;
static TickType_t waited;
esp_err_t spi_bus_initialize(unsigned id, const spi_bus_config_t* conf,
                             int dma) {
    assert(id == SPI2_HOST && !host && dma == SPI_DMA_DISABLED &&
           conf->sclk_io_num == 12);
    ++host;
    return ESP_OK;
}
esp_err_t spi_bus_add_device(unsigned id,
                             const spi_device_interface_config_t* conf,
                             spi_device_handle_t* dev) {
    assert(id == SPI2_HOST && host && !chip && conf->queue_size == 1);
    if (add_error)
        return ESP_ERR_NO_MEM;
    ++chip;
    *dev = &chip;
    return ESP_OK;
}
esp_err_t spi_bus_remove_device(spi_device_handle_t dev) {
    assert(dev == &chip && chip && !queued);
    --chip;
    return ESP_OK;
}
esp_err_t spi_bus_free(unsigned id) {
    assert(id == SPI2_HOST && host && !chip);
    --host;
    return ESP_OK;
}
esp_err_t spi_device_queue_trans(spi_device_handle_t dev, spi_transaction_t* t,
                                 TickType_t wait) {
    assert(dev == &chip && chip && !wait && !queued && t->length == 32);
    if (queue_full)
        return ESP_ERR_TIMEOUT;
    queued = t;
    ++submissions;
    return ESP_OK;
}
esp_err_t spi_device_get_trans_result(spi_device_handle_t dev,
                                      spi_transaction_t** out,
                                      TickType_t wait) {
    assert(dev == &chip && chip && queued);
    waited = wait;
    if (busy)
        return ESP_ERR_TIMEOUT;
    *out = queued;
    memcpy(queued->rx_data, queued->tx_data, 4);
    queued = NULL;
    return ESP_OK;
}

static unsigned timer, channel;
static bool channel_error, pause_error;
esp_err_t ledc_timer_pause(unsigned mode, unsigned index) {
    assert(mode == LEDC_LOW_SPEED_MODE && index == 0 && timer && !channel);
    return pause_error ? ESP_FAIL : ESP_OK;
}
esp_err_t ledc_timer_config(const ledc_timer_config_t* conf) {
    assert(conf->timer_num == 0);
    if (conf->deconfigure) {
        assert(timer && !channel);
        --timer;
    } else {
        assert(!timer && conf->freq_hz == 1000);
        ++timer;
    }
    return ESP_OK;
}
esp_err_t ledc_channel_config(const ledc_channel_config_t* conf) {
    assert(!channel && timer && conf->channel == 0 && conf->timer_sel == 0);
    if (channel_error)
        return ESP_ERR_NO_MEM;
    ++channel;
    return ESP_OK;
}
esp_err_t ledc_stop(unsigned mode, unsigned index, unsigned level) {
    assert(mode == LEDC_LOW_SPEED_MODE && index == 0 && !level && channel);
    --channel;
    return ESP_OK;
}
esp_err_t ledc_set_duty_and_update(unsigned mode, unsigned index, unsigned duty,
                                   unsigned hpoint) {
    assert(mode == LEDC_LOW_SPEED_MODE && index == 0 && duty == 128 &&
           !hpoint && channel);
    return ESP_OK;
}

static const xp_idf_gpio output = {1, 1}, input = {2, 0};
static void pins_and_serial(void) {
    const xp_idf_uart port = {1, 17, 18, 115200};
    install_error = true;
    assert(!xp_idf_uart_init(&port) && !deletes && !resets);
    install_error = false;
    param_error = true;
    assert(!xp_idf_uart_init(&port) && deletes == 1 && !resets);
    param_error = false;
    assert(xp_idf_gpio_init(&output) && xp_idf_gpio_init(&input));
    assert(!xp_idf_gpio_init(&output) &&
           xp_idf_io_error() == ESP_ERR_INVALID_STATE);
    assert(xp_idf_gpio_write(&output, 1) == ESP_OK);
    int value;
    assert(xp_idf_gpio_read(&input, &value) == ESP_OK && value == 1);
    assert(xp_idf_gpio_write(&input, 1) == ESP_ERR_INVALID_ARG);
    assert(xp_idf_uart_init(&port));
    const xp_idf_uart copy = port;
    uint8_t byte;
    assert(xp_idf_uart_read(&copy, &byte) == RT_FAULT);
    for (count = -1; count <= 1; ++count) {
        rt_io expected = count < 0 ? RT_FAULT : count == 0 ? RT_WAIT : RT_OK;
        assert(xp_idf_uart_read(&port, &byte) == expected);
        assert(xp_idf_uart_write(&port, 0x55) == expected);
    }
    assert(byte == 0x55);
    tx_error = true;
    assert(xp_idf_io_release_all() == ESP_ERR_TIMEOUT && serial && !resets);
    assert(xp_idf_uart_write(&port, 0x55) == RT_FAULT);
    tx_error = false;
    reset_error = true;
    assert(xp_idf_io_release_all() == ESP_FAIL && !serial && deletes == 2);
    reset_error = false;
    assert(xp_idf_io_release_all() == ESP_OK && deletes == 2);
    assert(xp_idf_gpio_write(&output, 1) == ESP_ERR_INVALID_STATE);
}
static void i2c(void) {
    const xp_idf_i2c port = {0, 4, 5, 100000};
    uint8_t reg = 0x75, value;
    assert(xp_idf_i2c_init(&port));
    assert(xp_idf_i2c_transfer(&port, 0, &reg, 1, &value, 1, 100) ==
           ESP_ERR_INVALID_ARG);
    assert(xp_idf_i2c_transfer(&port, 0x68, &reg, 1, &value, 1, 100) ==
               ESP_OK &&
           value == 0x68 && !device);
    remove_error = true;
    assert(xp_idf_i2c_transfer(&port, 0x68, NULL, 0, &value, 1, 100) ==
               ESP_FAIL &&
           device);
    assert(xp_idf_i2c_transfer(&port, 0x68, &reg, 1, NULL, 0, 100) ==
           ESP_ERR_INVALID_STATE);
    assert(xp_idf_io_release_all() == ESP_FAIL && device && bus);
    assert(!xp_idf_gpio_init(&input) &&
           xp_idf_io_error() == ESP_ERR_INVALID_STATE);
    remove_error = false;
    assert(xp_idf_io_release_all() == ESP_OK && !device && !bus);
    assert(xp_idf_i2c_init(&port));
    assert(xp_idf_io_release_all() == ESP_OK);
}
static void spi(void) {
    const xp_idf_spi port = {SPI2_HOST, 11, 13, 12, 10, 1000000};
    xp_idf_spi repeated = port;
    repeated.cs = repeated.sclk;
    assert(!xp_idf_spi_init(&repeated) &&
           xp_idf_io_error() == ESP_ERR_INVALID_ARG);
    add_error = true;
    assert(!xp_idf_spi_init(&port) && xp_idf_io_error() == ESP_ERR_NO_MEM &&
           !host);
    add_error = false;
    assert(xp_idf_spi_init(&port));
    uint8_t tx[] = {1, 2, 3, 4}, rx[4] = {0};
    queue_full = true;
    assert(xp_idf_spi_transfer(&port, tx, rx, 4, 1) == ESP_ERR_TIMEOUT &&
           !queued);
    assert(xp_idf_spi_finish(&port, rx, 4, 0) == ESP_ERR_INVALID_STATE);
    queue_full = false;
    busy = true;
    assert(xp_idf_spi_transfer(&port, tx, rx, 4, 1) == ESP_ERR_TIMEOUT &&
           waited == 1);
    memset(tx, 0, 4);
    assert(xp_idf_spi_transfer(&port, tx, rx, 4, 0) == ESP_ERR_INVALID_STATE &&
           submissions == 1);
    assert(xp_idf_spi_finish(&port, rx, 3, 0) == ESP_ERR_INVALID_SIZE &&
           queued);
    busy = false;
    assert(xp_idf_spi_finish(&port, rx, 4, 0) == ESP_OK && !waited &&
           rx[0] == 1 && rx[3] == 4);
    busy = true;
    assert(xp_idf_spi_transfer(&port, tx, NULL, 4, 10) == ESP_ERR_TIMEOUT &&
           queued);
    assert(xp_idf_io_release_all() == ESP_ERR_TIMEOUT && chip && host);
    busy = false;
    assert(xp_idf_io_release_all() == ESP_OK && !chip && !host);
}
static void pwm(void) {
    const xp_idf_pwm port = {0, 47, 1000};
    channel_error = true;
    assert(!xp_idf_pwm_init(&port) && !timer && !channel);
    channel_error = false;
    assert(xp_idf_pwm_init(&port));
    assert(xp_idf_pwm_write(&port, 128) == ESP_OK);
    pause_error = true;
    assert(xp_idf_io_release_all() == ESP_FAIL && timer && !channel);
    pause_error = false;
    assert(xp_idf_io_release_all() == ESP_OK && !timer);
    assert(xp_idf_io_release_all() == ESP_OK);
}
int main(void) {
    pins_and_serial();
    i2c();
    spi();
    pwm();
    return 0;
}
