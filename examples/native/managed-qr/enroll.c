#include <stdbool.h>

#include "qrcode.h"
#include <stdio.h>

static void display(esp_qrcode_handle_t code) {
    const int size = esp_qrcode_get_size(code);
    if (size >= 21 && esp_qrcode_get_module(code, 0, 0)) {
        esp_qrcode_print_console(code);
        printf("XPLAT PASS enrollment QR width=%d\n", size);
    }
}

void app_main(void) {
    esp_qrcode_config_t config = ESP_QRCODE_CONFIG_DEFAULT();
    config.display_func = display;
    if (esp_qrcode_generate(&config, "xplat://gateway/setup") != ESP_OK) {
        puts("QR generation failed");
    }
}
