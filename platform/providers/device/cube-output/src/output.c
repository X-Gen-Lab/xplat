#include "xp_output.h"
#include "xplat_cube.h"

static unsigned opened;

int xp_output_open(void) {
    GPIO_InitTypeDef pin = {0};
    if (opened || __get_IPSR())
        return -1;
    pin.Pin = GPIO_PIN_5;
    pin.Mode = GPIO_MODE_OUTPUT_PP;
    pin.Pull = GPIO_NOPULL;
    pin.Speed = GPIO_SPEED_FREQ_LOW;
    __HAL_RCC_GPIOA_CLK_ENABLE();
    /* Preload the inactive state before connecting the pad. */
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_5, GPIO_PIN_RESET);
    HAL_GPIO_Init(GPIOA, &pin);
    opened = 1;
    return 0;
}

int xp_output_write(unsigned level) {
    if (!opened || level > 1 || __get_IPSR())
        return -1;
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_5, level ? GPIO_PIN_SET : GPIO_PIN_RESET);
    return 0;
}

int xp_output_close(void) {
    if (xp_output_write(0))
        return -1;
    HAL_GPIO_DeInit(GPIOA, GPIO_PIN_5);
    /* Other owners can still be using this GPIO bank. */
    opened = 0;
    return 0;
}
