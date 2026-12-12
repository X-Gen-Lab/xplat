#include "xp_spi.h"
#include "xplat_cube.h"
static SPI_HandleTypeDef bus;
static unsigned opened;

static int release(void) {
    HAL_StatusTypeDef status = HAL_SPI_DeInit(&bus);
    __HAL_RCC_SPI1_FORCE_RESET();
    __HAL_RCC_SPI1_RELEASE_RESET();
    __HAL_RCC_SPI1_CLK_DISABLE();
    HAL_GPIO_DeInit(GPIOA, GPIO_PIN_5 | GPIO_PIN_6 | GPIO_PIN_7);
    opened = 0;
    return status == HAL_OK ? 0 : -1;
}

int xp_spi_open(void) {
    if (opened || __get_IPSR() || HAL_RCC_GetPCLK2Freq() != 16000000)
        return -1;
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_SPI1_CLK_ENABLE();
    GPIO_InitTypeDef pins = {0};
    pins.Pin = GPIO_PIN_5 | GPIO_PIN_6 | GPIO_PIN_7;
    pins.Mode = GPIO_MODE_AF_PP;
    pins.Speed = GPIO_SPEED_FREQ_HIGH;
    pins.Alternate = GPIO_AF5_SPI1;
    HAL_GPIO_Init(GPIOA, &pins);
    bus = (SPI_HandleTypeDef){0};
    bus.Instance = SPI1;
    bus.Init.Mode = SPI_MODE_MASTER;
    bus.Init.Direction = SPI_DIRECTION_2LINES;
    bus.Init.DataSize = SPI_DATASIZE_8BIT;
    bus.Init.CLKPolarity = SPI_POLARITY_LOW;
    bus.Init.CLKPhase = SPI_PHASE_1EDGE;
    bus.Init.NSS = SPI_NSS_SOFT;
    bus.Init.BaudRatePrescaler = SPI_BAUDRATEPRESCALER_16;
    bus.Init.FirstBit = SPI_FIRSTBIT_MSB;
    bus.Init.TIMode = SPI_TIMODE_DISABLE;
    bus.Init.CRCCalculation = SPI_CRCCALCULATION_DISABLE;
    bus.Init.CRCPolynomial = 7;
    if (HAL_SPI_Init(&bus) != HAL_OK) {
        (void)release();
        return -1;
    }
    opened = 1;
    return 0;
}

int xp_spi_transfer(const uint8_t* tx, uint8_t* rx, uint16_t bytes,
                    uint16_t timeout_ms) {
    uintptr_t a = (uintptr_t)tx, b = (uintptr_t)rx;
    if (!opened || !tx || !rx || !bytes || (a > b ? a - b : b - a) < bytes ||
        !timeout_ms || timeout_ms > 32767 || __get_IPSR() || __get_PRIMASK() ||
        __get_BASEPRI() || !(SysTick->CTRL & SysTick_CTRL_TICKINT_Msk))
        return -1;
    HAL_StatusTypeDef status =
        HAL_SPI_TransmitReceive(&bus, tx, rx, bytes, timeout_ms);
    if (status == HAL_TIMEOUT)
        return -2;
    return status == HAL_OK ? 0 : -1;
}

int xp_spi_close(void) {
    if (!opened || __get_IPSR())
        return -1;
    return release();
}
