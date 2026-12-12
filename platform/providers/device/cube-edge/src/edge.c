#include "xp_edge.h"
#include "xplat_cube.h"

static volatile uint32_t pending;
static unsigned opened;

void EXTI15_10_IRQHandler(void) {
    if (__HAL_GPIO_EXTI_GET_IT(GPIO_PIN_13)) {
        __HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_13);
        if (pending != UINT32_MAX)
            ++pending;
    }
}

int xp_edge_open(void) {
    if (opened || __get_IPSR())
        return -1;
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_SYSCFG_CLK_ENABLE();
    GPIO_InitTypeDef pad = {0};
    pad.Pin = GPIO_PIN_13;
    pad.Mode = GPIO_MODE_IT_FALLING;
    pad.Pull = GPIO_PULLUP;
    HAL_GPIO_Init(GPIOC, &pad);
    pending = 0;
    __HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_13);
    NVIC_ClearPendingIRQ(EXTI15_10_IRQn);
    NVIC_SetPriority(EXTI15_10_IRQn, 6);
    NVIC_EnableIRQ(EXTI15_10_IRQn);
    opened = 1;
    return 0;
}

int xp_edge_take(uint32_t* out) {
    if (!opened || !out || __get_IPSR() || __get_PRIMASK())
        return -1;
    __disable_irq();
    *out = pending;
    pending = 0;
    __enable_irq();
    return 0;
}

int xp_edge_close(void) {
    if (!opened || __get_IPSR())
        return -1;
    NVIC_DisableIRQ(EXTI15_10_IRQn);
    HAL_GPIO_DeInit(GPIOC, GPIO_PIN_13);
    __HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_13);
    NVIC_ClearPendingIRQ(EXTI15_10_IRQn);
    opened = 0;
    return 0;
}
