#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "driver/uart.h"
#include "freertos/FreeRTOS.h"
#include "soc/soc_caps.h"
#include "xp_idf_io.h"
#include <limits.h>
#include <string.h>

typedef enum {
    UNINITIALIZED,
    INITIALIZING,
    READY,
    ACTIVE,
    STOPPING,
    RELEASED
} phase;
typedef struct instance instance;
struct instance {
    const void* binding;
    esp_err_t (*stop)(instance*);
    instance* previous;
    phase state;
};

static instance* latest;
static esp_err_t last_error;
static instance gpio[SOC_GPIO_PIN_COUNT], uart[SOC_UART_HP_NUM],
    pwm[SOC_LEDC_TIMER_NUM];

typedef struct {
    instance owner;
    i2c_master_bus_handle_t bus;
    i2c_master_dev_handle_t device;
} i2c_slot;
static i2c_slot buses[SOC_HP_I2C_NUM];

typedef struct {
    instance owner;
    spi_device_handle_t device;
    spi_transaction_t transfer;
    bool pending;
} spi_slot;
static spi_slot hosts[SOC_SPI_PERIPH_NUM];

static int reject(esp_err_t status) {
    last_error = status;
    return 0;
}

esp_err_t xp_idf_io_error(void) {
    return last_error;
}

static int begin(instance* item, const void* binding,
                 esp_err_t (*stop)(instance*)) {
    /* An interrupted unwind still owns its native resources. Require the
     * owner to resume cleanup before starting any new instances. */
    if ((latest && latest->state == STOPPING) ||
        (item->state != UNINITIALIZED && item->state != RELEASED))
        return reject(ESP_ERR_INVALID_STATE);
    *item = (instance){binding, stop, latest, INITIALIZING};
    latest = item;
    return 1;
}

static esp_err_t release(void) {
    instance* item = latest;
    item->state = STOPPING;
    esp_err_t result = item->stop ? item->stop(item) : ESP_OK;
    if (result == ESP_OK) {
        latest = item->previous;
        *item = (instance){.state = RELEASED};
    }
    return result;
}

esp_err_t xp_idf_io_release_all(void) {
    while (latest) {
        esp_err_t status = release();
        if (status != ESP_OK)
            return status;
    }
    return ESP_OK;
}

static int complete(instance* item, esp_err_t status) {
    last_error = status;
    if (status == ESP_OK) {
        item->state = READY;
        return 1;
    }
    esp_err_t cleanup = release();
    if (cleanup != ESP_OK)
        last_error = cleanup;
    return 0;
}

static bool use(instance* item, const void* binding) {
    if (item->binding != binding ||
        (item->state != READY && item->state != ACTIVE))
        return false;
    item->state = ACTIVE;
    return true;
}

static bool input_pin(uint32_t pin) {
    return pin < SOC_GPIO_PIN_COUNT && GPIO_IS_VALID_GPIO((int)pin);
}

static bool output_pin(uint32_t pin) {
    return pin < SOC_GPIO_PIN_COUNT && GPIO_IS_VALID_OUTPUT_GPIO((int)pin);
}

static esp_err_t stop_gpio(instance* item) {
    const xp_idf_gpio* b = item->binding;
    return gpio_reset_pin(b->io);
}

int xp_idf_gpio_init(const xp_idf_gpio* b) {
    if (!b || !input_pin(b->io) || b->output > 1 ||
        (b->output && !output_pin(b->io)))
        return reject(ESP_ERR_INVALID_ARG);
    instance* item = &gpio[b->io];
    if (!begin(item, b, stop_gpio))
        return 0;
    gpio_config_t config = {.pin_bit_mask = UINT64_C(1) << b->io,
                            .mode =
                                b->output ? GPIO_MODE_OUTPUT : GPIO_MODE_INPUT};
    esp_err_t status = b->output ? gpio_set_level(b->io, 0) : ESP_OK;
    if (status == ESP_OK)
        status = gpio_config(&config);
    return complete(item, status);
}

esp_err_t xp_idf_gpio_write(const xp_idf_gpio* b, int high) {
    if (!b || !b->output || !output_pin(b->io))
        return ESP_ERR_INVALID_ARG;
    if (!use(&gpio[b->io], b))
        return ESP_ERR_INVALID_STATE;
    return gpio_set_level(b->io, high != 0);
}

esp_err_t xp_idf_gpio_read(const xp_idf_gpio* b, int* high) {
    if (!b || b->output || !input_pin(b->io) || !high)
        return ESP_ERR_INVALID_ARG;
    if (!use(&gpio[b->io], b))
        return ESP_ERR_INVALID_STATE;
    *high = gpio_get_level(b->io);
    return ESP_OK;
}

static esp_err_t reset_uart_pins(instance* item) {
    const xp_idf_uart* b = item->binding;
    esp_err_t status = gpio_reset_pin(b->tx);
    return status == ESP_OK ? gpio_reset_pin(b->rx) : status;
}

static esp_err_t delete_uart(instance* item) {
    const xp_idf_uart* b = item->binding;
    return uart_driver_delete(b->selector);
}

static esp_err_t stop_uart(instance* item) {
    const xp_idf_uart* b = item->binding;
    esp_err_t status = uart_wait_tx_done(b->selector, pdMS_TO_TICKS(100));
    if (status == ESP_OK)
        status = delete_uart(item);
    if (status != ESP_OK)
        return status;
    item->stop = reset_uart_pins;
    return item->stop(item);
}

int xp_idf_uart_init(const xp_idf_uart* b) {
    if (!b || b->selector >= SOC_UART_HP_NUM || !output_pin(b->tx) ||
        !input_pin(b->rx) || b->tx == b->rx || !b->baudrate ||
        b->baudrate > INT_MAX)
        return reject(ESP_ERR_INVALID_ARG);
    instance* item = &uart[b->selector];
    if (!begin(item, b, NULL))
        return 0;
    const uart_config_t config = {.baud_rate = b->baudrate,
                                  .data_bits = UART_DATA_8_BITS,
                                  .parity = UART_PARITY_DISABLE,
                                  .stop_bits = UART_STOP_BITS_1,
                                  .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
                                  .source_clk = UART_SCLK_DEFAULT};
    esp_err_t status = uart_driver_install(b->selector, 1024, 0, 0, NULL, 0);
    if (status == ESP_OK) {
        /* No pins or outstanding TX belong to this driver until routing. */
        item->stop = delete_uart;
        status = uart_param_config(b->selector, &config);
    }
    if (status == ESP_OK) {
        item->stop = stop_uart;
        status = uart_set_pin(b->selector, b->tx, b->rx, UART_PIN_NO_CHANGE,
                              UART_PIN_NO_CHANGE);
    }
    return complete(item, status);
}

rt_io xp_idf_uart_read(const void* binding, uint8_t* octet) {
    const xp_idf_uart* b = binding;
    if (!b || !octet || b->selector >= SOC_UART_HP_NUM ||
        !use(&uart[b->selector], b))
        return RT_FAULT;
    int count = uart_read_bytes(b->selector, octet, 1, 0);
    return count == 1 ? RT_OK : count == 0 ? RT_WAIT : RT_FAULT;
}

rt_io xp_idf_uart_write(const void* binding, uint8_t octet) {
    const xp_idf_uart* b = binding;
    if (!b || b->selector >= SOC_UART_HP_NUM || !use(&uart[b->selector], b))
        return RT_FAULT;
    int count = uart_tx_chars(b->selector, (const char*)&octet, 1);
    return count == 1 ? RT_OK : count == 0 ? RT_WAIT : RT_FAULT;
}

static esp_err_t remove_device(i2c_slot* slot) {
    if (!slot->device)
        return ESP_OK;
    esp_err_t status = i2c_master_bus_rm_device(slot->device);
    if (status == ESP_OK)
        slot->device = NULL;
    return status;
}

static esp_err_t stop_i2c(instance* item) {
    const xp_idf_i2c* b = item->binding;
    i2c_slot* slot = &buses[b->selector];
    esp_err_t status = remove_device(slot);
    if (status == ESP_OK && slot->bus) {
        status = i2c_del_master_bus(slot->bus);
        if (status == ESP_OK)
            slot->bus = NULL;
    }
    return status;
}

int xp_idf_i2c_init(const xp_idf_i2c* b) {
    if (!b || b->selector >= SOC_HP_I2C_NUM || !output_pin(b->sda) ||
        !output_pin(b->scl) || b->sda == b->scl || !b->frequency_hz)
        return reject(ESP_ERR_INVALID_ARG);
    i2c_slot* slot = &buses[b->selector];
    if (!begin(&slot->owner, b, stop_i2c))
        return 0;
    const i2c_master_bus_config_t config = {.i2c_port = b->selector,
                                            .sda_io_num = b->sda,
                                            .scl_io_num = b->scl,
                                            .clk_source = I2C_CLK_SRC_DEFAULT,
                                            .glitch_ignore_cnt = 7};
    return complete(&slot->owner, i2c_new_master_bus(&config, &slot->bus));
}

esp_err_t xp_idf_i2c_transfer(const xp_idf_i2c* b, uint8_t address,
                              const uint8_t* tx, size_t sent, uint8_t* rx,
                              size_t received, uint16_t timeout_ms) {
    if (!b || b->selector >= SOC_HP_I2C_NUM || address < 8 || address > 119 ||
        !timeout_ms || (!sent && !received) || (sent && !tx) ||
        (received && !rx))
        return ESP_ERR_INVALID_ARG;
    i2c_slot* slot = &buses[b->selector];
    if (!use(&slot->owner, b) || slot->device)
        return ESP_ERR_INVALID_STATE;
    const i2c_device_config_t device = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                                        .device_address = address,
                                        .scl_speed_hz = b->frequency_hz};
    esp_err_t status =
        i2c_master_bus_add_device(slot->bus, &device, &slot->device);
    if (status != ESP_OK)
        return status;
    if (sent && received)
        status = i2c_master_transmit_receive(slot->device, tx, sent, rx,
                                             received, timeout_ms);
    else if (sent)
        status = i2c_master_transmit(slot->device, tx, sent, timeout_ms);
    else
        status = i2c_master_receive(slot->device, rx, received, timeout_ms);
    esp_err_t cleanup = remove_device(slot);
    return cleanup == ESP_OK ? status : cleanup;
}

static esp_err_t reap(spi_slot* slot, uint8_t* rx, size_t capacity,
                      uint16_t timeout_ms) {
    if (!slot->pending)
        return ESP_ERR_INVALID_STATE;
    size_t bytes = slot->transfer.length / 8;
    if (rx && capacity < bytes)
        return ESP_ERR_INVALID_SIZE;
    spi_transaction_t* result = NULL;
    /* Zero explicitly polls. Do not turn positive sub-tick waits into polls. */
    TickType_t wait =
        ((uint32_t)timeout_ms * configTICK_RATE_HZ + 999u) / 1000u;
    esp_err_t status = spi_device_get_trans_result(slot->device, &result, wait);
    if (result == &slot->transfer)
        slot->pending = false;
    if (status != ESP_OK)
        return status;
    if (slot->pending)
        return ESP_ERR_INVALID_STATE;
    if (rx)
        memcpy(rx, result->rx_data, bytes);
    return ESP_OK;
}

static esp_err_t stop_spi(instance* item) {
    const xp_idf_spi* b = item->binding;
    spi_slot* slot = &hosts[b->selector];
    esp_err_t status = slot->pending ? reap(slot, NULL, 0, 0) : ESP_OK;
    if (status == ESP_OK && slot->device) {
        status = spi_bus_remove_device(slot->device);
        if (status == ESP_OK)
            slot->device = NULL;
    }
    return status == ESP_OK ? spi_bus_free(b->selector) : status;
}

int xp_idf_spi_init(const xp_idf_spi* b) {
    if (!b || b->selector < SPI2_HOST || b->selector >= SOC_SPI_PERIPH_NUM ||
        !output_pin(b->mosi) || !input_pin(b->miso) || !output_pin(b->sclk) ||
        !output_pin(b->cs) || !b->frequency_hz || b->frequency_hz > INT_MAX ||
        b->mosi == b->miso || b->mosi == b->sclk || b->mosi == b->cs ||
        b->miso == b->sclk || b->miso == b->cs || b->sclk == b->cs)
        return reject(ESP_ERR_INVALID_ARG);
    spi_slot* slot = &hosts[b->selector];
    if (!begin(&slot->owner, b, NULL))
        return 0;
    const spi_bus_config_t bus = {.mosi_io_num = b->mosi,
                                  .miso_io_num = b->miso,
                                  .sclk_io_num = b->sclk,
                                  .quadwp_io_num = -1,
                                  .quadhd_io_num = -1};
    const spi_device_interface_config_t config = {.clock_speed_hz =
                                                      b->frequency_hz,
                                                  .spics_io_num = b->cs,
                                                  .queue_size = 1};
    esp_err_t status = spi_bus_initialize(b->selector, &bus, SPI_DMA_DISABLED);
    if (status == ESP_OK) {
        slot->owner.stop = stop_spi;
        status = spi_bus_add_device(b->selector, &config, &slot->device);
    }
    return complete(&slot->owner, status);
}

esp_err_t xp_idf_spi_finish(const xp_idf_spi* b, uint8_t* rx, size_t capacity,
                            uint16_t timeout_ms) {
    if (!b || b->selector >= SOC_SPI_PERIPH_NUM)
        return ESP_ERR_INVALID_ARG;
    spi_slot* slot = &hosts[b->selector];
    if (!use(&slot->owner, b))
        return ESP_ERR_INVALID_STATE;
    return reap(slot, rx, capacity, timeout_ms);
}

esp_err_t xp_idf_spi_transfer(const xp_idf_spi* b, const uint8_t* tx,
                              uint8_t* rx, size_t size, uint16_t timeout_ms) {
    if (!b || b->selector >= SOC_SPI_PERIPH_NUM || !tx || !size || size > 4)
        return ESP_ERR_INVALID_ARG;
    spi_slot* slot = &hosts[b->selector];
    if (!use(&slot->owner, b) || slot->pending)
        return ESP_ERR_INVALID_STATE;
    slot->transfer = (spi_transaction_t){.flags = SPI_TRANS_USE_TXDATA |
                                                  SPI_TRANS_USE_RXDATA,
                                         .length = size * 8};
    memcpy(slot->transfer.tx_data, tx, size);
    esp_err_t status = spi_device_queue_trans(slot->device, &slot->transfer, 0);
    if (status != ESP_OK)
        return status;
    slot->pending = true;
    return reap(slot, rx, size, timeout_ms);
}

static esp_err_t release_pwm_pin(instance* item) {
    const xp_idf_pwm* b = item->binding;
    return gpio_reset_pin(b->out);
}

static esp_err_t stop_timer(instance* item) {
    const xp_idf_pwm* b = item->binding;
    const ledc_timer_config_t config = {.speed_mode = LEDC_LOW_SPEED_MODE,
                                        .timer_num = b->selector,
                                        .deconfigure = true};
    esp_err_t status = ledc_timer_pause(config.speed_mode, config.timer_num);
    if (status == ESP_OK)
        status = ledc_timer_config(&config);
    if (status != ESP_OK)
        return status;
    item->stop = release_pwm_pin;
    return item->stop(item);
}

static esp_err_t stop_pwm(instance* item) {
    const xp_idf_pwm* b = item->binding;
    esp_err_t status = ledc_stop(LEDC_LOW_SPEED_MODE, b->selector, 0);
    if (status != ESP_OK)
        return status;
    item->stop = stop_timer;
    return stop_timer(item);
}

int xp_idf_pwm_init(const xp_idf_pwm* b) {
    if (!b || b->selector >= SOC_LEDC_TIMER_NUM || !output_pin(b->out) ||
        !b->frequency_hz)
        return reject(ESP_ERR_INVALID_ARG);
    instance* item = &pwm[b->selector];
    if (!begin(item, b, NULL))
        return 0;
    const ledc_timer_config_t timer = {.speed_mode = LEDC_LOW_SPEED_MODE,
                                       .timer_num = b->selector,
                                       .duty_resolution = LEDC_TIMER_8_BIT,
                                       .freq_hz = b->frequency_hz,
                                       .clk_cfg = LEDC_AUTO_CLK};
    const ledc_channel_config_t channel = {.gpio_num = b->out,
                                           .speed_mode = LEDC_LOW_SPEED_MODE,
                                           .channel = b->selector,
                                           .timer_sel = b->selector};
    esp_err_t status = ledc_timer_config(&timer);
    if (status == ESP_OK) {
        item->stop = stop_timer;
        status = ledc_channel_config(&channel);
        if (status == ESP_OK)
            item->stop = stop_pwm;
    }
    return complete(item, status);
}

esp_err_t xp_idf_pwm_write(const xp_idf_pwm* b, uint8_t duty) {
    if (!b || b->selector >= SOC_LEDC_TIMER_NUM)
        return ESP_ERR_INVALID_ARG;
    if (!use(&pwm[b->selector], b))
        return ESP_ERR_INVALID_STATE;
    return ledc_set_duty_and_update(LEDC_LOW_SPEED_MODE, b->selector, duty, 0);
}
