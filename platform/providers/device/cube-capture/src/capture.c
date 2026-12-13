#include "xp_capture.h"
#include "xplat_cube.h"

static TIM_HandleTypeDef timer;
static unsigned opened;

static int release(void) {
    HAL_StatusTypeDef status = HAL_TIM_IC_DeInit(&timer);
    __HAL_RCC_TIM3_FORCE_RESET();
    __HAL_RCC_TIM3_RELEASE_RESET();
    __HAL_RCC_TIM3_CLK_DISABLE();
    HAL_GPIO_DeInit(GPIOB, GPIO_PIN_4);
    opened = 0;
    return status == HAL_OK ? 0 : -1;
}

int xp_capture_open(void) {
    if (opened || __get_IPSR() || HAL_RCC_GetPCLK1Freq() != XPLAT_APB1_HZ ||
        (RCC->CFGR & RCC_CFGR_PPRE1))
        return -1;
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_TIM3_CLK_ENABLE();
    GPIO_InitTypeDef pin = {0};
    pin.Mode = GPIO_MODE_AF_PP;
    pin.Pin = GPIO_PIN_4;
    pin.Alternate = GPIO_AF2_TIM3;
    HAL_GPIO_Init(GPIOB, &pin);
    timer = (TIM_HandleTypeDef){0};
    timer.Instance = TIM3;
    timer.Init.Prescaler = 15;
    timer.Init.Period = 65535;
    timer.Init.CounterMode = TIM_COUNTERMODE_UP;
    timer.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    TIM_IC_InitTypeDef channel = {0};
    channel.ICPolarity = TIM_INPUTCHANNELPOLARITY_RISING;
    channel.ICSelection = TIM_ICSELECTION_DIRECTTI;
    channel.ICPrescaler = TIM_ICPSC_DIV1;
    if (HAL_TIM_IC_Init(&timer) != HAL_OK ||
        HAL_TIM_IC_ConfigChannel(&timer, &channel, TIM_CHANNEL_1) != HAL_OK ||
        HAL_TIM_IC_Start(&timer, TIM_CHANNEL_1) != HAL_OK) {
        (void)release();
        return -1;
    }
    opened = 1;
    return 0;
}

int xp_capture_take(uint16_t* timestamp) {
    if (!opened || !timestamp || __get_IPSR())
        return -1;
    if (!__HAL_TIM_GET_FLAG(&timer, TIM_FLAG_CC1))
        return 0;
    uint16_t value = (uint16_t)HAL_TIM_ReadCapturedValue(&timer, TIM_CHANNEL_1);
    if (__HAL_TIM_GET_FLAG(&timer, TIM_FLAG_CC1OF)) {
        __HAL_TIM_CLEAR_FLAG(&timer, TIM_FLAG_CC1OF);
        return -2;
    }
    *timestamp = value;
    return 1;
}

int xp_capture_close(void) {
    if (!opened || __get_IPSR())
        return -1;
    HAL_StatusTypeDef status = HAL_TIM_IC_Stop(&timer, TIM_CHANNEL_1);
    return release() || status != HAL_OK ? -1 : 0;
}
