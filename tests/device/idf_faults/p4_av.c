#include "xp_idf_p4.h"
#include "xp_idf_p4_video.h"
#include <string.h>

/* Exercise the pinned station controller only. Frame forwarding, codec,
 * USB devices and card media require separate native validation. */
static int audio, supply;
static bool enabled, host, slot, usb, draining;
static bool audio_error, slot_error, media_error, partial, empty, disable_error;
static int64_t elapsed;
static unsigned frames;
static const xp_idf_i2s mic = {0, 13, 12, 10, 9, 11, 16000};
static const xp_idf_sdmmc sd = {0, 39, 40, 41, 42, 44, 43};

esp_err_t i2s_new_channel(const i2s_chan_config_t* cfg, i2s_chan_handle_t* tx,
                          i2s_chan_handle_t* rx) {
    assert(!audio && !tx && !cfg->port);
    *rx = &audio;
    ++audio;
    return ESP_OK;
}
esp_err_t i2s_del_channel(i2s_chan_handle_t rx) {
    assert(rx == &audio && audio && !enabled && !supply);
    --audio;
    return ESP_OK;
}
esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t rx,
                                    const i2s_std_config_t* cfg) {
    assert(rx == &audio && cfg->clk_cfg == mic.sample_rate &&
           cfg->gpio_cfg.dout == I2S_GPIO_UNUSED);
    return audio_error ? ESP_FAIL : ESP_OK;
}
esp_err_t i2s_channel_enable(i2s_chan_handle_t rx) {
    assert(rx == &audio && audio && !enabled);
    enabled = true;
    return ESP_OK;
}
esp_err_t i2s_channel_read(i2s_chan_handle_t rx, void* data, size_t n,
                           size_t* result, unsigned timeout) {
    assert(rx == &audio && enabled && n == 512 && timeout == 250);
    memset(data, 0, n);
    ((int16_t*)data)[0] = 42;
    *result = partial ? n - 2 : n;
    return ESP_OK;
}
esp_err_t i2s_channel_disable(i2s_chan_handle_t rx) {
    assert(rx == &audio && enabled);
    if (disable_error)
        return ESP_FAIL;
    enabled = false;
    return ESP_OK;
}
esp_err_t sd_pwr_ctrl_new_on_chip_ldo(const sd_pwr_ctrl_ldo_config_t* cfg,
                                      sd_pwr_ctrl_handle_t* result) {
    assert(!supply && cfg->ldo_chan_id == 4);
    ++supply;
    *result = &supply;
    return ESP_OK;
}
esp_err_t sd_pwr_ctrl_del_on_chip_ldo(sd_pwr_ctrl_handle_t rail) {
    assert(rail == &supply && supply && !host && !slot);
    --supply;
    return ESP_OK;
}
esp_err_t sdmmc_host_init(void) {
    assert(supply && !host);
    host = true;
    return ESP_OK;
}
esp_err_t sdmmc_host_deinit(void) {
    assert(host && !slot);
    host = false;
    return ESP_OK;
}
esp_err_t sdmmc_host_init_slot(int number, const sdmmc_slot_config_t* cfg) {
    assert(!number && host && !slot && cfg->width == 4 && cfg->d0 == 39 &&
           cfg->clk == 43);
    if (slot_error)
        return ESP_FAIL;
    slot = true;
    return ESP_OK;
}
esp_err_t sdmmc_host_deinit_slot(int number) {
    assert(!number && host && slot);
    slot = host = false;
    return ESP_OK;
}
esp_err_t sdmmc_card_init(const sdmmc_host_t* cfg, sdmmc_card_t* card) {
    assert(host && slot && cfg->pwr_ctrl_handle == &supply &&
           cfg->command_timeout_ms == 500);
    card->csd.capacity = 16777216;
    card->csd.sector_size = 512;
    return media_error ? ESP_ERR_TIMEOUT : ESP_OK;
}
esp_err_t sdmmc_get_status(sdmmc_card_t* card) {
    assert(slot && card->csd.capacity);
    return ESP_OK;
}
int64_t esp_timer_get_time(void) {
    return elapsed;
}
esp_err_t usb_host_install(const usb_host_config_t* cfg) {
    assert(!usb && cfg->intr_flags == ESP_INTR_FLAG_LEVEL1);
    usb = true;
    return ESP_OK;
}
esp_err_t usb_host_lib_handle_events(unsigned ticks, uint32_t* events) {
    assert(usb && ticks == pdMS_TO_TICKS(20));
    elapsed += 20000;
    if (draining) {
        draining = false;
        *events = USB_HOST_LIB_EVENT_FLAGS_ALL_FREE;
    }
    return empty ? ESP_ERR_TIMEOUT : ESP_OK;
}
esp_err_t usb_host_lib_info(usb_host_lib_info_t* info) {
    assert(usb);
    info->num_devices = empty ? 0 : 1;
    return ESP_OK;
}
esp_err_t usb_host_device_free_all(void) {
    assert(usb);
    if (empty)
        return ESP_OK;
    draining = true;
    return ESP_ERR_NOT_FINISHED;
}
esp_err_t usb_host_uninstall(void) {
    assert(usb && !draining);
    usb = false;
    return ESP_OK;
}
esp_err_t xp_idf_p4_forward_frame(uint32_t* crc, bool* quarantine) {
    assert(!*quarantine && !usb && !enabled);
    *crc = ++frames;
    return ESP_OK;
}

static void start(void) {
    assert(xp_idf_i2s_init(&mic));
    assert(xp_idf_sdmmc_init(&sd));
}
static void release(void) {
    assert(xp_idf_p4_release() == ESP_OK);
    assert(!audio && !supply && !host && !slot && !usb);
}
int main(void) {
    xp_idf_capture result = {0};
    audio_error = true;
    assert(!xp_idf_i2s_init(&mic) && !audio && xp_idf_p4_error() == ESP_FAIL);
    audio_error = false;
    assert(xp_idf_i2s_init(&mic));
    slot_error = true;
    assert(!xp_idf_sdmmc_init(&sd) && !supply && !host && audio);
    release();
    slot_error = false;
    media_error = true;
    assert(!xp_idf_sdmmc_init(&sd) && !supply && !host && !slot &&
           xp_idf_p4_error() == ESP_ERR_TIMEOUT);
    media_error = false;
    start();
    partial = true;
    assert(xp_idf_p4_capture(&mic, &sd, &result) == ESP_ERR_INVALID_SIZE &&
           !enabled);
    assert(xp_idf_p4_capture(&mic, &sd, &result) == ESP_ERR_INVALID_STATE);
    release();
    partial = false;
    start();
    empty = true;
    assert(xp_idf_p4_capture(&mic, &sd, &result) == ESP_ERR_TIMEOUT &&
           elapsed == 2000000 && !frames);
    release();
    empty = false;
    start();
    assert(xp_idf_p4_capture(&mic, &sd, &result) == ESP_OK && frames == 1);
    assert(result.card_bytes == UINT64_C(8589934592) && result.minimum == 0 &&
           result.maximum == 42 && result.usb_devices == 1);
    release();
    start();
    disable_error = true;
    assert(xp_idf_p4_capture(&mic, &sd, &result) == ESP_FAIL && enabled);
    disable_error = false;
    /* A later successful cleanup still cannot erase the prior stop fault. */
    assert(xp_idf_p4_release() == ESP_ERR_INVALID_STATE && !enabled && !audio);
    assert(!xp_idf_i2s_init(&mic) &&
           xp_idf_p4_error() == ESP_ERR_INVALID_STATE);
    assert(!xp_idf_sdmmc_init(&sd) && !supply);
    return 0;
}
