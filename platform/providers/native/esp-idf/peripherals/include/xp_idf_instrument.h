#ifndef XP_IDF_INSTRUMENT_H
#define XP_IDF_INSTRUMENT_H

#include "esp_err.h"
#include <stdint.h>

/** \file xp_idf_instrument.h
 * Native IDF loopback station. One pinned task owns the instrument and
 * serializes calls. Both resolver-owned pins must be free of active drivers
 * and jumpered together. Never attach this test to a live CAN bus. Requires
 * PM and the native task watchdog. Each hardware wait is bounded by 100 ms.
 */
typedef struct {
    uint32_t reset_reason;
    uint8_t application_sha256[32];
    int adc_raw;
    int edges;
    uint32_t period_us;
    uint64_t elapsed_us;
    uint8_t can_echo;
} xp_idf_observation;

/** \brief Read the input ADC, count and time pulses, then perform a TWAI
 * self-test. Returns native errors. A result is valid only on ESP_OK. The call
 * owns driver handles and ISR buffers through teardown. Retry after a
 * measurement failure. On a teardown failure the station rejects reuse until
 * restart.
 */
esp_err_t xp_idf_instrument(uint32_t output, uint32_t sense,
                            xp_idf_observation* result);
#endif
