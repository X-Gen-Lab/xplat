#include "esp_lcd_touch_ft5x06.h"
#include <stdio.h>

void app_main(void) {
    esp_lcd_touch_config_t config = {.x_max = 320, .y_max = 240};
    if (esp_lcd_touch_new_i2c_ft5x06(NULL, &config, NULL) ==
        ESP_ERR_INVALID_ARG) {
        puts("XPLAT PASS touch invalid IO rejected before transfer");
    }
}
