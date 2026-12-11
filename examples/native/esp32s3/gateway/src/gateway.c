#include "driver/uart.h"
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "xplat_link.h"

enum {
    LINK_TX = 17,
    LINK_RX = 18,
    MAX_PAYLOAD = 32,
    MAX_WIRE = 2 * (MAX_PAYLOAD + 3) + 2
};

void app_main(void) {
    const uart_port_t port = UART_NUM_1;
    const uart_config_t config = {
        .baud_rate = 115200,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    xplat_link_rx parser;
    uint8_t payload[MAX_PAYLOAD];
    uint8_t reply[MAX_WIRE];
    uint8_t octet;

    ESP_ERROR_CHECK(uart_driver_install(port, 1024, 0, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &config));
    ESP_ERROR_CHECK(uart_set_pin(port, LINK_TX, LINK_RX, UART_PIN_NO_CHANGE,
                                 UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(
        xplat_link_init(&parser, payload, sizeof payload) ? ESP_OK : ESP_FAIL);

    for (;;) {
        size_t length = 0;
        int count = uart_read_bytes(port, &octet, 1, portMAX_DELAY);
        ESP_ERROR_CHECK(count >= 0 ? ESP_OK : ESP_FAIL);
        if (count == 1 &&
            xplat_link_feed(&parser, octet, &length) == XPLAT_LINK_FRAME) {
            size_t size =
                xplat_link_encode(payload, length, reply, sizeof reply);
            ESP_ERROR_CHECK(size > 0 && uart_write_bytes(port, reply, size) ==
                                            (int)size
                                ? ESP_OK
                                : ESP_FAIL);
        }
    }
}
