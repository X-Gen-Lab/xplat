#include "stm32g4xx_hal.h"
#include "xplat_link.h"

static volatile uint32_t version;
static volatile uint8_t accepted;

void SysTick_Handler(void) {
    HAL_IncTick();
}

void _init(void) {
}

int main(void) {
    const uint8_t message[] = {0x7e, 3, 'a', 'b', 'c', 0x82, 0xca, 0x7e};
    uint8_t payload[3];
    xplat_link_rx parser;
    size_t size = 0;
    if (SysTick_Config(SystemCoreClock / 1000U) != 0U) {
        return 1;
    }
    version = HAL_GetHalVersion();
    if (xplat_link_init(&parser, payload, sizeof(payload))) {
        for (size_t i = 0; i < sizeof(message); ++i) {
            if (xplat_link_feed(&parser, message[i], &size) ==
                XPLAT_LINK_FRAME) {
                accepted = size == sizeof(payload) && payload[0] == 'a' &&
                           payload[1] == 'b' && payload[2] == 'c';
            }
        }
    }
    for (;;) {
        __WFI();
    }
}
