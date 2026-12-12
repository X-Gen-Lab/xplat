#ifndef XP_TEST_P4_DOUBLE_H
#define XP_TEST_P4_DOUBLE_H
#include "common.h"

#define I2S_CHANNEL_DEFAULT_CONFIG(id, role)                                   \
    { (id) }
#define I2S_STD_CLK_DEFAULT_CONFIG(rate)                (rate)
#define I2S_STD_PHILIP_SLOT_DEFAULT_CONFIG(width, mode) 0
#define SDMMC_HOST_DEFAULT()                                                   \
    { 0 }
#define pdMS_TO_TICKS(ms) ((ms) / 10u)
enum {
    ESP_ERR_INVALID_RESPONSE = 100,
    ESP_ERR_NOT_FINISHED,
    ESP_INTR_FLAG_LEVEL1 = 1,
    USB_HOST_LIB_EVENT_FLAGS_ALL_FREE = 2,
    SDMMC_HOST_SLOT_0 = 0,
    SDMMC_SLOT_NO_CD = -1,
    SDMMC_SLOT_NO_WP = -1,
    I2S_GPIO_UNUSED = -1
};
typedef int* i2s_chan_handle_t;
typedef int* sd_pwr_ctrl_handle_t;
typedef struct {
    unsigned port;
} i2s_chan_config_t;
typedef struct {
    unsigned clk_cfg, slot_cfg;
    struct {
        int mclk, bclk, ws, dout, din;
    } gpio_cfg;
} i2s_std_config_t;
typedef struct {
    int ldo_chan_id;
} sd_pwr_ctrl_ldo_config_t;
typedef struct {
    int width, cd, wp, d0, d1, d2, d3, clk, cmd;
} sdmmc_slot_config_t;
typedef struct {
    int slot, command_timeout_ms;
    sd_pwr_ctrl_handle_t pwr_ctrl_handle;
} sdmmc_host_t;
typedef struct {
    struct {
        uint32_t capacity, sector_size;
    } csd;
} sdmmc_card_t;
typedef struct {
    int intr_flags;
} usb_host_config_t;
typedef struct {
    int num_devices;
} usb_host_lib_info_t;
esp_err_t i2s_new_channel(const i2s_chan_config_t*, i2s_chan_handle_t*,
                          i2s_chan_handle_t*);
esp_err_t i2s_del_channel(i2s_chan_handle_t);
esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t, const i2s_std_config_t*);
esp_err_t i2s_channel_read(i2s_chan_handle_t, void*, size_t, size_t*, unsigned);
esp_err_t i2s_channel_enable(i2s_chan_handle_t);
esp_err_t i2s_channel_disable(i2s_chan_handle_t);
esp_err_t sd_pwr_ctrl_new_on_chip_ldo(const sd_pwr_ctrl_ldo_config_t*,
                                      sd_pwr_ctrl_handle_t*);
esp_err_t sd_pwr_ctrl_del_on_chip_ldo(sd_pwr_ctrl_handle_t);
esp_err_t sdmmc_host_init(void);
esp_err_t sdmmc_host_deinit(void);
esp_err_t sdmmc_host_init_slot(int, const sdmmc_slot_config_t*);
esp_err_t sdmmc_host_deinit_slot(int);
esp_err_t sdmmc_card_init(const sdmmc_host_t*, sdmmc_card_t*);
esp_err_t sdmmc_get_status(sdmmc_card_t*);
int64_t esp_timer_get_time(void);
esp_err_t usb_host_install(const usb_host_config_t*);
esp_err_t usb_host_uninstall(void);
esp_err_t usb_host_lib_handle_events(unsigned, uint32_t*);
esp_err_t usb_host_lib_info(usb_host_lib_info_t*);
esp_err_t usb_host_device_free_all(void);
#endif
