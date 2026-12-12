#ifndef XP_IDF_P4_VIDEO_H
#define XP_IDF_P4_VIDEO_H

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

/* Single owner in station.c. A cleanup error requires reset before reuse. */
esp_err_t xp_idf_p4_forward_frame(uint32_t* crc, bool* quarantine);

#endif
