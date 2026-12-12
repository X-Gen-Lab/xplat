#include "driver/gpio.h"
#include "driver/gptimer.h"
#include "driver/mcpwm_cap.h"
#include "driver/pulse_cnt.h"
#include "driver/rmt_tx.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_pm.h"
#include "esp_system.h"
#include "esp_task_wdt.h"
#include "esp_twai.h"
#include "esp_twai_onchip.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "soc/soc_caps.h"
#include "xp_idf_instrument.h"

#if !SOC_PCNT_SUPPORTED || !SOC_MCPWM_SUPPORTED || !SOC_RMT_SUPPORTED ||       \
    !SOC_TWAI_SUPPORTED
#error This station needs PCNT, MCPWM, RMT and TWAI
#endif

enum {
    LIMIT_MS = 100,
    TIMEBASE_HZ = 1000000,
    BEACON_ID = 0x321,
    TEST_BYTE = 0xa5
};

/* No ISR, queued frame or RMT payload borrows the caller's stack. A driver
 * unable to tear down keeps its storage and permanently blocks reuse. */
static bool locked_out;
static StaticQueue_t queue_state;
static uint32_t queue_data[4];
static QueueHandle_t mailbox;
static uint8_t payload = TEST_BYTE;
static twai_frame_t beacon = {
    .header = {.id = BEACON_ID, .dlc = 1}, .buffer = &payload, .buffer_len = 1};

#define TRY(call)                                                              \
    do {                                                                       \
        status = (call);                                                       \
        if (status != ESP_OK)                                                  \
            goto cleanup;                                                      \
    } while (0)
#define CLOSE(call)                                                            \
    do {                                                                       \
        esp_err_t error = (call);                                              \
        if (error != ESP_OK) {                                                 \
            locked_out = true;                                                 \
            status = error;                                                    \
        }                                                                      \
    } while (0)

static esp_err_t sample_adc(int pin, int* raw) {
    adc_unit_t unit;
    adc_channel_t channel;
    esp_err_t status = adc_oneshot_io_to_channel(pin, &unit, &channel);
    if (status != ESP_OK)
        return status;
    if (unit != ADC_UNIT_1)
        return ESP_ERR_NOT_SUPPORTED;
    const adc_oneshot_unit_init_cfg_t config = {.unit_id = unit};
    const adc_oneshot_chan_cfg_t input = {.bitwidth = ADC_BITWIDTH_DEFAULT,
                                          .atten = ADC_ATTEN_DB_12};
    adc_oneshot_unit_handle_t adc = NULL;
    TRY(adc_oneshot_new_unit(&config, &adc));
    TRY(adc_oneshot_config_channel(adc, channel, &input));
    TRY(adc_oneshot_read(adc, channel, raw));
cleanup:
    if (adc)
        CLOSE(adc_oneshot_del_unit(adc));
    return status;
}

static bool IRAM_ATTR captured(mcpwm_cap_channel_handle_t channel,
                               const mcpwm_capture_event_data_t* event,
                               void* context) {
    (void)channel;
    BaseType_t wake = pdFALSE;
    xQueueSendFromISR(context, &event->cap_value, &wake);
    return wake == pdTRUE;
}

static esp_err_t send_pulses(int pin) {
    const rmt_tx_channel_config_t output = {.gpio_num = pin,
                                            .clk_src = RMT_CLK_SRC_DEFAULT,
                                            .resolution_hz = TIMEBASE_HZ,
                                            .mem_block_symbols =
                                                SOC_RMT_MEM_WORDS_PER_CHANNEL,
                                            .trans_queue_depth = 1};
    const rmt_copy_encoder_config_t encoder_config = {};
    const rmt_transmit_config_t once = {0};
    /* At 1 MHz each 500 + 500 tick pair is exactly one millisecond. */
    static rmt_symbol_word_t pattern[] = {
        {.level0 = 1, .duration0 = 500, .level1 = 0, .duration1 = 500},
        {.level0 = 1, .duration0 = 500, .level1 = 0, .duration1 = 500},
        {.level0 = 1, .duration0 = 500, .level1 = 0, .duration1 = 500}};
    rmt_encoder_handle_t encoder = NULL;
    rmt_channel_handle_t transmitter = NULL;
    bool enabled = false;
    esp_err_t status;
    TRY(rmt_new_copy_encoder(&encoder_config, &encoder));
    TRY(rmt_new_tx_channel(&output, &transmitter));
    TRY(rmt_enable(transmitter));
    enabled = true;
    TRY(rmt_transmit(transmitter, encoder, pattern, sizeof pattern, &once));
    TRY(rmt_tx_wait_all_done(transmitter, LIMIT_MS));
cleanup:
    if (enabled)
        CLOSE(rmt_disable(transmitter));
    if (transmitter)
        CLOSE(rmt_del_channel(transmitter));
    if (encoder && !locked_out)
        CLOSE(rmt_del_encoder(encoder));
    return status;
}

/* One physical input intentionally fans out to both input-only observers.
 * PCNT verifies the number of edges and MCPWM captures their timestamps. */
static esp_err_t measure(int out, int in, xp_idf_observation* result) {
    const pcnt_unit_config_t count = {.high_limit = 100, .low_limit = -100};
    const pcnt_chan_config_t edge = {.edge_gpio_num = in, .level_gpio_num = -1};
    const mcpwm_capture_timer_config_t timer_config = {
        .group_id = 0, .clk_src = MCPWM_CAPTURE_CLK_SRC_DEFAULT};
    const mcpwm_capture_channel_config_t channel_config = {
        .gpio_num = in, .prescale = 1, .flags.pos_edge = true};
    const mcpwm_capture_event_callbacks_t callbacks = {.on_cap = captured};
    pcnt_unit_handle_t unit = NULL;
    pcnt_channel_handle_t counter = NULL;
    mcpwm_cap_timer_handle_t timer = NULL;
    mcpwm_cap_channel_handle_t capture = NULL;
    bool counting = false, enabled = false, listening = false, timing = false,
         running = false;
    uint32_t resolution, stamps[3];
    esp_err_t status;
    xQueueReset(mailbox);
    TRY(pcnt_new_unit(&count, &unit));
    TRY(pcnt_new_channel(unit, &edge, &counter));
    TRY(pcnt_channel_set_edge_action(counter, PCNT_CHANNEL_EDGE_ACTION_INCREASE,
                                     PCNT_CHANNEL_EDGE_ACTION_HOLD));
    TRY(mcpwm_new_capture_timer(&timer_config, &timer));
    TRY(mcpwm_new_capture_channel(timer, &channel_config, &capture));
    TRY(mcpwm_capture_channel_register_event_callbacks(capture, &callbacks,
                                                       mailbox));
    TRY(mcpwm_capture_timer_get_resolution(timer, &resolution));
    TRY(mcpwm_capture_channel_enable(capture));
    listening = true;
    TRY(mcpwm_capture_timer_enable(timer));
    timing = true;
    TRY(mcpwm_capture_timer_start(timer));
    running = true;
    TRY(pcnt_unit_enable(unit));
    enabled = true;
    TRY(pcnt_unit_clear_count(unit));
    TRY(pcnt_unit_start(unit));
    counting = true;
    TRY(send_pulses(out));
    TRY(pcnt_unit_get_count(unit, &result->edges));
    for (size_t i = 0; i < 3; ++i) {
        if (xQueueReceive(mailbox, &stamps[i], pdMS_TO_TICKS(LIMIT_MS)) !=
            pdTRUE) {
            status = ESP_ERR_TIMEOUT;
            goto cleanup;
        }
    }
    result->period_us =
        (uint64_t)(stamps[2] - stamps[0]) * TIMEBASE_HZ / (2 * resolution);
    if (result->edges != 3 || result->period_us < 990 ||
        result->period_us > 1010)
        status = ESP_ERR_INVALID_RESPONSE;
cleanup:
    if (counting)
        CLOSE(pcnt_unit_stop(unit));
    if (enabled)
        CLOSE(pcnt_unit_disable(unit));
    if (counter)
        CLOSE(pcnt_del_channel(counter));
    if (unit)
        CLOSE(pcnt_del_unit(unit));
    if (running)
        CLOSE(mcpwm_capture_timer_stop(timer));
    if (timing)
        CLOSE(mcpwm_capture_timer_disable(timer));
    if (listening)
        CLOSE(mcpwm_capture_channel_disable(capture));
    if (capture)
        CLOSE(mcpwm_del_capture_channel(capture));
    if (timer)
        CLOSE(mcpwm_del_capture_timer(timer));
    return status;
}

static bool IRAM_ATTR received(twai_node_handle_t node,
                               const twai_rx_done_event_data_t* event,
                               void* context) {
    (void)event;
    uint8_t bytes[8];
    twai_frame_t frame = {.buffer = bytes, .buffer_len = sizeof bytes};
    BaseType_t wake = pdFALSE;
    if (twai_node_receive_from_isr(node, &frame) == ESP_OK &&
        frame.header.id == BEACON_ID && frame.header.dlc == 1 &&
        !frame.header.rtr) {
        uint32_t octet = bytes[0];
        xQueueSendFromISR(context, &octet, &wake);
    }
    return wake == pdTRUE;
}

static esp_err_t can_echo(int out, int in, xp_idf_observation* result) {
    const twai_onchip_node_config_t config = {
        .io_cfg = {.tx = out,
                   .rx = in,
                   .quanta_clk_out = -1,
                   .bus_off_indicator = -1},
        .bit_timing.bitrate = 500000,
        .tx_queue_depth = 1,
        .flags = {.enable_self_test = true, .enable_loopback = true}};
    const twai_event_callbacks_t callbacks = {.on_rx_done = received};
    twai_node_handle_t node = NULL;
    bool enabled = false;
    uint32_t octet;
    esp_err_t status;
    xQueueReset(mailbox);
    TRY(twai_new_node_onchip(&config, &node));
    TRY(twai_node_register_event_callbacks(node, &callbacks, mailbox));
    TRY(twai_node_enable(node));
    enabled = true;
    TRY(twai_node_transmit(node, &beacon, LIMIT_MS));
    TRY(twai_node_transmit_wait_all_done(node, LIMIT_MS));
    if (!xQueueReceive(mailbox, &octet, pdMS_TO_TICKS(LIMIT_MS)))
        status = ESP_ERR_TIMEOUT;
    else if (octet != TEST_BYTE)
        status = ESP_ERR_INVALID_RESPONSE;
    else
        result->can_echo = octet;
cleanup:
    if (enabled)
        CLOSE(twai_node_disable(node));
    if (node)
        CLOSE(twai_node_delete(node));
    return status;
}

esp_err_t xp_idf_instrument(uint32_t output, uint32_t sense,
                            xp_idf_observation* result) {
    if (!result || output == sense || output >= SOC_GPIO_PIN_COUNT ||
        sense >= SOC_GPIO_PIN_COUNT ||
        !GPIO_IS_VALID_OUTPUT_GPIO((int)output) ||
        !GPIO_IS_VALID_GPIO((int)sense))
        return ESP_ERR_INVALID_ARG;
    if (locked_out || mailbox)
        return ESP_ERR_INVALID_STATE;
    const esp_partition_t* app = esp_ota_get_running_partition();
    if (!app)
        return ESP_ERR_INVALID_STATE;
    mailbox = xQueueCreateStatic(4, sizeof(uint32_t), (uint8_t*)queue_data,
                                 &queue_state);
    if (!mailbox)
        return ESP_ERR_NO_MEM;
    esp_pm_lock_handle_t lock = NULL;
    esp_task_wdt_user_handle_t watchdog = NULL;
    gptimer_handle_t timer = NULL;
    const gptimer_config_t config = {.clk_src = GPTIMER_CLK_SRC_DEFAULT,
                                     .direction = GPTIMER_COUNT_UP,
                                     .resolution_hz = TIMEBASE_HZ};
    bool awake = false, enabled = false, running = false;
    esp_err_t status;
    result->reset_reason = esp_reset_reason();
    TRY(esp_partition_get_sha256(app, result->application_sha256));
    TRY(esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "instrument", &lock));
    TRY(esp_pm_lock_acquire(lock));
    awake = true;
    TRY(esp_task_wdt_add_user("instrument", &watchdog));
    TRY(gptimer_new_timer(&config, &timer));
    TRY(gptimer_enable(timer));
    enabled = true;
    TRY(gptimer_start(timer));
    running = true;
    TRY(gpio_set_level(output, 0));
    TRY(gpio_set_direction(output, GPIO_MODE_OUTPUT));
    TRY(sample_adc(sense, &result->adc_raw));
    TRY(measure(output, sense, result));
    TRY(esp_task_wdt_reset_user(watchdog));
    TRY(can_echo(output, sense, result));
    TRY(gptimer_get_raw_count(timer, &result->elapsed_us));
cleanup:
    if (running)
        CLOSE(gptimer_stop(timer));
    if (enabled)
        CLOSE(gptimer_disable(timer));
    if (timer)
        CLOSE(gptimer_del_timer(timer));
    if (watchdog)
        CLOSE(esp_task_wdt_delete_user(watchdog));
    if (awake)
        CLOSE(esp_pm_lock_release(lock));
    if (lock)
        CLOSE(esp_pm_lock_delete(lock));
    CLOSE(gpio_reset_pin(output));
    CLOSE(gpio_reset_pin(sense));
    if (!locked_out) {
        vQueueDelete(mailbox);
        mailbox = NULL;
    }
    return status;
}
