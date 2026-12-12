#include "xp_devices.h"
#include <stdio.h>

void app_main(void) {
    xp_idf_capture result;
    esp_err_t status =
        xp_devices_init()
            ? xp_idf_p4_capture(&xp_port_diagnostic_capture_audio,
                                &xp_port_diagnostic_capture_sd, &result)
            : xp_idf_p4_error();
    esp_err_t cleanup = xp_idf_p4_release();
    if (status != ESP_OK || cleanup != ESP_OK) {
        printf("XPLAT capture failed status=%s cleanup=%s\n",
               esp_err_to_name(status), esp_err_to_name(cleanup));
        return;
    }
    printf("XPLAT PASS capture card_bytes=%llu audio=[%d,%d] usb_devices=%d "
           "frame_crc32=%08x\n",
           (unsigned long long)result.card_bytes, result.minimum,
           result.maximum, result.usb_devices, (unsigned)result.frame_crc32);
}
