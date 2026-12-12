#include "driver/isp.h"
#include "esp_cache.h"
#include "esp_cam_ctlr.h"
#include "esp_cam_ctlr_csi.h"
#include "esp_crc.h"
#include "esp_heap_caps.h"
#include "esp_lcd_mipi_dsi.h"
#include "esp_lcd_panel_ops.h"
#include "esp_ldo_regulator.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "xp_idf_p4_video.h"

enum { WIDTH = 640, HEIGHT = 480, BYTES = WIDTH * HEIGHT * 2, WINDOW_MS = 500 };
typedef enum { FRAME, FAULT, VSYNC } signal_type;
static struct {
    StaticQueue_t control;
    signal_type messages[4];
    QueueHandle_t queue;
    uint16_t* frame;
} events;

static bool IRAM_ATTR post(signal_type signal) {
    BaseType_t wake = pdFALSE;
    xQueueSendFromISR(events.queue, &signal, &wake);
    return wake == pdTRUE;
}

static bool IRAM_ATTR captured(esp_cam_ctlr_handle_t camera,
                               esp_cam_ctlr_trans_t* transfer, void* context) {
    (void)camera;
    (void)context;
    return post(transfer->buffer == events.frame &&
                        transfer->received_size == BYTES
                    ? FRAME
                    : FAULT);
}

static bool IRAM_ATTR failed(esp_cam_ctlr_handle_t camera,
                             const esp_cam_ctlr_error_event_data_t* error,
                             void* context) {
    (void)camera;
    (void)error;
    (void)context;
    return post(FAULT);
}

static bool IRAM_ATTR refreshed(esp_lcd_panel_handle_t panel,
                                esp_lcd_dpi_panel_event_data_t* data,
                                void* context) {
    (void)panel;
    (void)data;
    (void)context;
    return post(VSYNC);
}

static esp_err_t wait_for(signal_type expected) {
    signal_type signal;
    if (!xQueueReceive(events.queue, &signal, pdMS_TO_TICKS(WINDOW_MS)))
        return ESP_ERR_TIMEOUT;
    return signal == expected ? ESP_OK : ESP_ERR_INVALID_RESPONSE;
}

#define TRY(call)                                                              \
    do {                                                                       \
        status = (call);                                                       \
        if (status != ESP_OK)                                                  \
            goto cleanup;                                                      \
    } while (0)
/* Leave callback data, the PHY supply and any DMA buffers alive if a native
 * stop fails. The station refuses reuse. No callback borrows the task stack. */
#define STOP(call)                                                             \
    do {                                                                       \
        esp_err_t err = (call);                                                \
        if (err != ESP_OK) {                                                   \
            *quarantine = true;                                                \
            return err;                                                        \
        }                                                                      \
    } while (0)

esp_err_t xp_idf_p4_forward_frame(uint32_t* crc, bool* quarantine) {
    if (!crc || !quarantine)
        return ESP_ERR_INVALID_ARG;
    if (*quarantine || events.queue)
        return ESP_ERR_INVALID_STATE;
    const esp_ldo_channel_config_t rail = {.chan_id = 3, .voltage_mv = 2500};
    /* P4 revision 1 does not support bridge color conversion. The fixture
     * emits RGB565 over CSI. The ISP routes it directly to the bridge. */
    const esp_cam_ctlr_csi_config_t receiver = {
        .ctlr_id = 0,
        .h_res = WIDTH,
        .v_res = HEIGHT,
        .lane_bit_rate_mbps = 400,
        .data_lane_num = 2,
        .input_data_color_type = CAM_CTLR_COLOR_RGB565,
        .output_data_color_type = CAM_CTLR_COLOR_RGB565,
        .queue_items = 1};
    const esp_isp_processor_cfg_t pipeline = {
        .clk_hz = 80000000,
        .input_data_source = ISP_INPUT_DATA_SOURCE_CSI,
        .input_data_color_type = ISP_COLOR_RGB565,
        .output_data_color_type = ISP_COLOR_RGB565,
        .h_res = WIDTH,
        .v_res = HEIGHT,
        .flags.bypass_isp = true};
    const esp_cam_ctlr_evt_cbs_t streaming = {.on_trans_finished = captured,
                                              .on_error = failed};
    const esp_lcd_dsi_bus_config_t transmitter = {
        .bus_id = 0, .num_data_lanes = 2, .lane_bit_rate_mbps = 1000};
    const esp_lcd_dpi_panel_config_t display = {
        .dpi_clk_src = MIPI_DSI_DPI_CLK_SRC_DEFAULT,
        .dpi_clock_freq_mhz = 48,
        .in_color_format = LCD_COLOR_FMT_RGB565,
        .out_color_format = LCD_COLOR_FMT_RGB565,
        .video_timing = {.h_size = 1024,
                         .v_size = 600,
                         .hsync_back_porch = 120,
                         .hsync_pulse_width = 10,
                         .hsync_front_porch = 120,
                         .vsync_back_porch = 20,
                         .vsync_pulse_width = 1,
                         .vsync_front_porch = 10}};
    const esp_lcd_dpi_panel_event_callbacks_t refresh = {.on_vsync = refreshed};
    esp_ldo_channel_handle_t supply = NULL;
    esp_cam_ctlr_handle_t camera = NULL;
    esp_lcd_dsi_bus_handle_t bus = NULL;
    esp_lcd_panel_handle_t panel = NULL;
    isp_proc_handle_t isp = NULL;
    esp_err_t status;
    bool enabled = false, processing = false, started = false;
    events.queue = xQueueCreateStatic(
        4, sizeof(signal_type), (uint8_t*)events.messages, &events.control);
    if (!events.queue)
        return ESP_ERR_NO_MEM;
    TRY(esp_ldo_acquire_channel(&rail, &supply));
    TRY(esp_cam_new_csi_ctlr(&receiver, &camera));
    TRY(esp_cam_ctlr_register_event_callbacks(camera, &streaming, NULL));
    TRY(esp_cam_ctlr_enable(camera));
    enabled = true;
    TRY(esp_isp_new_processor(&pipeline, &isp));
    TRY(esp_isp_enable(isp));
    processing = true;
    events.frame =
        heap_caps_aligned_alloc(128, BYTES, MALLOC_CAP_SPIRAM | MALLOC_CAP_DMA);
    if (!events.frame) {
        status = ESP_ERR_NO_MEM;
        goto cleanup;
    }
    /* The driver copies the descriptor to its queue and starts with its
     * backup buffer. Only the queued destination generates a completion. */
    esp_cam_ctlr_trans_t transfer = {
        .buffer = events.frame, .buflen = BYTES, .received_size = BYTES};
    TRY(esp_cam_ctlr_start(camera));
    started = true;
    TRY(esp_cam_ctlr_receive(camera, &transfer, WINDOW_MS));
    TRY(wait_for(FRAME));
    STOP(esp_cam_ctlr_stop(camera));
    started = false;
    STOP(esp_cam_ctlr_disable(camera));
    enabled = false;
    if (uxQueueMessagesWaiting(events.queue)) {
        status = ESP_ERR_INVALID_RESPONSE;
        goto cleanup;
    }
    TRY(esp_cache_msync(events.frame, BYTES, ESP_CACHE_MSYNC_FLAG_DIR_M2C));
    size_t n = 1;
    while (n < WIDTH * HEIGHT && events.frame[n] == events.frame[0])
        ++n;
    if (n == WIDTH * HEIGHT) {
        status = ESP_ERR_INVALID_RESPONSE;
        goto cleanup;
    }
    *crc = esp_crc32_le(0, (const uint8_t*)events.frame, BYTES);
    TRY(esp_lcd_new_dsi_bus(&transmitter, &bus));
    TRY(esp_lcd_new_panel_dpi(bus, &display, &panel));
    TRY(esp_lcd_dpi_panel_register_event_callbacks(panel, &refresh, NULL));
    TRY(esp_lcd_panel_init(panel));
    /* DMA2D is disabled. draw_bitmap copies to the driver's own frame
     * buffer before returning. Wait for a complete subsequent scan-out. */
    TRY(esp_lcd_panel_draw_bitmap(panel, 0, 0, WIDTH, HEIGHT, events.frame));
    xQueueReset(events.queue);
    TRY(wait_for(VSYNC));
    TRY(wait_for(VSYNC));
cleanup:
    if (panel)
        STOP(esp_lcd_panel_del(panel));
    if (bus)
        STOP(esp_lcd_del_dsi_bus(bus));
    if (started)
        STOP(esp_cam_ctlr_stop(camera));
    if (enabled)
        STOP(esp_cam_ctlr_disable(camera));
    if (camera)
        STOP(esp_cam_ctlr_del(camera));
    if (processing)
        STOP(esp_isp_disable(isp));
    if (isp)
        STOP(esp_isp_del_processor(isp));
    heap_caps_free(events.frame);
    events.frame = NULL;
    vQueueDelete(events.queue);
    events.queue = NULL;
    if (supply)
        STOP(esp_ldo_release_channel(supply));
    return status;
}
