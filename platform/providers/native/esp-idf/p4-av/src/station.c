#include "driver/i2s_std.h"
#include "driver/sdmmc_host.h"
#include "esp_intr_alloc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "sd_pwr_ctrl_by_on_chip_ldo.h"
#include "sdmmc_cmd.h"
#include "usb/usb_host.h"
#include "xp_idf_p4.h"
#include "xp_idf_p4_video.h"

typedef enum {
    UNINITIALIZED,
    INITIALIZING,
    READY,
    ACTIVE,
    STOPPING,
    RELEASED
} state;
typedef struct endpoint endpoint;
struct endpoint {
    const void* owner;
    state phase;
    esp_err_t (*release)(void);
    endpoint* previous;
};

static endpoint audio, storage, *top;
static i2s_chan_handle_t rx;
static sd_pwr_ctrl_handle_t supply;
static sdmmc_card_t card;
static bool host_ready, slot_ready, enabled, quarantine;
static esp_err_t error;

static esp_err_t release_audio(void) {
    if (enabled) {
        esp_err_t status = i2s_channel_disable(rx);
        if (status != ESP_OK)
            return status;
        enabled = false;
    }
    if (rx) {
        esp_err_t status = i2s_del_channel(rx);
        if (status != ESP_OK)
            return status;
        rx = NULL;
    }
    return ESP_OK;
}

static esp_err_t release_sd(void) {
    if (host_ready) {
        const xp_idf_sdmmc* b = storage.owner;
        esp_err_t status = slot_ready ? sdmmc_host_deinit_slot(b->selector)
                                      : sdmmc_host_deinit();
        if (status != ESP_OK)
            return status;
        host_ready = slot_ready = false;
    }
    if (supply) {
        esp_err_t status = sd_pwr_ctrl_del_on_chip_ldo(supply);
        if (status != ESP_OK)
            return status;
        supply = NULL;
    }
    return ESP_OK;
}

static esp_err_t pop(void) {
    endpoint* item = top;
    item->phase = STOPPING;
    esp_err_t status = item->release();
    if (status != ESP_OK)
        quarantine = true;
    else
        item->phase = RELEASED;
    top = item->previous;
    return status;
}

esp_err_t xp_idf_p4_release(void) {
    esp_err_t status = ESP_OK;
    while (top) {
        esp_err_t result = pop();
        if (result != ESP_OK)
            status = result;
    }
    return status == ESP_OK && quarantine ? ESP_ERR_INVALID_STATE : status;
}

esp_err_t xp_idf_p4_error(void) {
    return error;
}

static bool start(endpoint* item, const void* owner,
                  esp_err_t (*release)(void)) {
    if (quarantine ||
        (item->phase != UNINITIALIZED && item->phase != RELEASED)) {
        error = ESP_ERR_INVALID_STATE;
        return false;
    }
    *item = (endpoint){owner, INITIALIZING, release, top};
    top = item;
    return true;
}

static int finish(esp_err_t status) {
    error = status;
    if (status == ESP_OK) {
        top->phase = READY;
        return 1;
    }
    esp_err_t cleanup = pop();
    if (cleanup != ESP_OK)
        error = cleanup;
    return 0;
}

int xp_idf_i2s_init(const xp_idf_i2s* b) {
    if (!b || b->selector != 0 || !b->sample_rate) {
        error = ESP_ERR_INVALID_ARG;
        return 0;
    }
    if (!start(&audio, b, release_audio))
        return 0;
    const i2s_chan_config_t channel =
        I2S_CHANNEL_DEFAULT_CONFIG(b->selector, I2S_ROLE_MASTER);
    const i2s_std_config_t format = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(b->sample_rate),
        .slot_cfg = I2S_STD_PHILIP_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                       I2S_SLOT_MODE_MONO),
        .gpio_cfg = {.mclk = b->mclk,
                     .bclk = b->bclk,
                     .ws = b->ws,
                     .dout = I2S_GPIO_UNUSED,
                     .din = b->din}};
    esp_err_t status = i2s_new_channel(&channel, NULL, &rx);
    if (status == ESP_OK)
        status = i2s_channel_init_std_mode(rx, &format);
    return finish(status);
}

int xp_idf_sdmmc_init(const xp_idf_sdmmc* b) {
    if (!b || b->selector != SDMMC_HOST_SLOT_0) {
        error = ESP_ERR_INVALID_ARG;
        return 0;
    }
    if (!start(&storage, b, release_sd))
        return 0;
    const sd_pwr_ctrl_ldo_config_t power = {.ldo_chan_id = 4};
    const sdmmc_slot_config_t slot = {.width = 4,
                                      .cd = SDMMC_SLOT_NO_CD,
                                      .wp = SDMMC_SLOT_NO_WP,
                                      .d0 = b->d0,
                                      .d1 = b->d1,
                                      .d2 = b->d2,
                                      .d3 = b->d3,
                                      .clk = b->clk,
                                      .cmd = b->cmd};
    sdmmc_host_t host = SDMMC_HOST_DEFAULT();
    host.slot = b->selector;
    host.command_timeout_ms = 500;
    esp_err_t status = sd_pwr_ctrl_new_on_chip_ldo(&power, &supply);
    if (status != ESP_OK)
        return finish(status);
    host.pwr_ctrl_handle = supply;
    status = sdmmc_host_init();
    if (status != ESP_OK)
        return finish(status);
    host_ready = true;
    status = sdmmc_host_init_slot(host.slot, &slot);
    if (status != ESP_OK)
        return finish(status);
    slot_ready = true;
    return finish(sdmmc_card_init(&host, &card));
}

/* The library is our only event consumer. No device is opened or claimed. */
static esp_err_t pump(int* count) {
    const int64_t end = esp_timer_get_time() + 2000000;
    do {
        uint32_t events = 0;
        esp_err_t status =
            usb_host_lib_handle_events(pdMS_TO_TICKS(20), &events);
        if (status != ESP_OK && status != ESP_ERR_TIMEOUT)
            return status;
        if (!count) {
            if (events & USB_HOST_LIB_EVENT_FLAGS_ALL_FREE)
                return ESP_OK;
        } else {
            usb_host_lib_info_t info;
            status = usb_host_lib_info(&info);
            if (status != ESP_OK)
                return status;
            if (info.num_devices > 0) {
                *count = info.num_devices;
                return ESP_OK;
            }
        }
    } while (esp_timer_get_time() < end);
    return ESP_ERR_TIMEOUT;
}

static esp_err_t enumerate(int* devices) {
    const usb_host_config_t config = {.intr_flags = ESP_INTR_FLAG_LEVEL1};
    esp_err_t status = usb_host_install(&config);
    if (status != ESP_OK)
        return status;
    status = pump(devices);
    esp_err_t cleanup = usb_host_device_free_all();
    if (cleanup == ESP_ERR_NOT_FINISHED)
        cleanup = pump(NULL);
    if (cleanup == ESP_OK)
        cleanup = usb_host_uninstall();
    if (cleanup != ESP_OK) {
        quarantine = true;
        return cleanup;
    }
    return status;
}

static esp_err_t sample(xp_idf_capture* result) {
    int16_t samples[256];
    size_t read = 0;
    esp_err_t status = i2s_channel_enable(rx);
    if (status != ESP_OK)
        return status;
    enabled = true;
    status = i2s_channel_read(rx, samples, sizeof samples, &read, 250);
    esp_err_t cleanup = i2s_channel_disable(rx);
    if (cleanup != ESP_OK) {
        /* Preserve the stop fault even if release_audio can subsequently
         * drain the channel. Reuse requires a fresh station after reset. */
        quarantine = true;
        return cleanup;
    }
    enabled = false;
    if (status != ESP_OK)
        return status;
    if (read != sizeof samples)
        return ESP_ERR_INVALID_SIZE;
    result->minimum = result->maximum = samples[0];
    for (size_t i = 1; i < sizeof samples / sizeof *samples; ++i) {
        if (samples[i] < result->minimum)
            result->minimum = samples[i];
        if (samples[i] > result->maximum)
            result->maximum = samples[i];
    }
    return result->maximum > result->minimum ? ESP_OK
                                             : ESP_ERR_INVALID_RESPONSE;
}

esp_err_t xp_idf_p4_capture(const xp_idf_i2s* a, const xp_idf_sdmmc* sd,
                            xp_idf_capture* result) {
    if (!a || !sd || !result)
        return ESP_ERR_INVALID_ARG;
    if (quarantine || audio.owner != a || storage.owner != sd ||
        audio.phase != READY || storage.phase != READY)
        return ESP_ERR_INVALID_STATE;
    audio.phase = storage.phase = ACTIVE;
    esp_err_t status = sdmmc_get_status(&card);
    if (status != ESP_OK)
        return status;
    result->card_bytes = (uint64_t)card.csd.capacity * card.csd.sector_size;
    if (!result->card_bytes)
        return ESP_ERR_INVALID_SIZE;
    status = sample(result);
    if (status == ESP_OK)
        status = enumerate(&result->usb_devices);
    if (status == ESP_OK)
        status = xp_idf_p4_forward_frame(&result->frame_crc32, &quarantine);
    return status;
}
