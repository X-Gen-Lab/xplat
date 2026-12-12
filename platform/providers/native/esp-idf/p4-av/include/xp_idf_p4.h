#ifndef XP_IDF_P4_H
#define XP_IDF_P4_H

#include "esp_err.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** \file xp_idf_p4.h
 * Native P4 station. One pinned task owns both statically bound endpoints,
 * the USB host, and the camera/display pipeline. Never call from an ISR.
 * Retain the generated bindings through release, including on startup error.
 */
typedef struct {
    uint32_t selector, mclk, bclk, ws, dout, din, sample_rate;
} xp_idf_i2s;

typedef struct {
    uint32_t selector, d0, d1, d2, d3, cmd, clk;
} xp_idf_sdmmc;

typedef struct {
    uint64_t card_bytes;
    int16_t minimum, maximum;
    int usb_devices;
    uint32_t frame_crc32;
} xp_idf_capture;

/** \brief Generated startup hooks. Return 1 on success. */
int xp_idf_i2s_init(const xp_idf_i2s* port);
int xp_idf_sdmmc_init(const xp_idf_sdmmc* port);
esp_err_t xp_idf_p4_error(void);

/** \brief Check an inserted SD card, sample audio, count enumerated USB
 * devices and forward one complete CSI frame to the DSI display. One
 * acquisition per initialization. See station documentation for fixture
 * and time limits. Only ESP_OK publishes valid observations.
 */
esp_err_t xp_idf_p4_capture(const xp_idf_i2s* audio, const xp_idf_sdmmc* sd,
                            xp_idf_capture* result);

/** \brief Release in reverse startup order, also after partial startup.
 * Any cleanup failure quarantines the station until reset.
 */
esp_err_t xp_idf_p4_release(void);

#ifdef __cplusplus
}
#endif
#endif
