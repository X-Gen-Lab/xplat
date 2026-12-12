#include "xp_i2c.h"
#include "xplat_cube.h"
static I2C_HandleTypeDef bus;
static unsigned opened;

static int release(void) {
    HAL_StatusTypeDef status = HAL_I2C_DeInit(&bus);
    __HAL_RCC_I2C1_FORCE_RESET();
    __HAL_RCC_I2C1_RELEASE_RESET();
    __HAL_RCC_I2C1_CLK_DISABLE();
    HAL_GPIO_DeInit(GPIOB, GPIO_PIN_8 | GPIO_PIN_9);
    opened = 0;
    return status == HAL_OK ? 0 : -1;
}

int xp_i2c_open(void) {
    if (opened || __get_IPSR() || HAL_RCC_GetPCLK1Freq() != 16000000 ||
        (RCC->CCIPR & RCC_CCIPR_I2C1SEL))
        return -1;
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_I2C1_CLK_ENABLE();
    GPIO_InitTypeDef pins = {0};
    pins.Pin = GPIO_PIN_8 | GPIO_PIN_9;
    pins.Mode = GPIO_MODE_AF_OD;
    pins.Speed = GPIO_SPEED_FREQ_HIGH;
    pins.Alternate = GPIO_AF4_I2C1;
    HAL_GPIO_Init(GPIOB, &pins);
    bus = (I2C_HandleTypeDef){0};
    bus.Instance = I2C1;
    /* 16 MHz PCLK1, 250 ns prescaled tick, SCLDEL=6, SDADEL=2,
     * SCLH=20 and SCLL=22 ticks. Requires external pull-ups. */
    bus.Init.Timing = 0x30521315u;
    bus.Init.AddressingMode = I2C_ADDRESSINGMODE_7BIT;
    bus.Init.DualAddressMode = I2C_DUALADDRESS_DISABLE;
    bus.Init.GeneralCallMode = I2C_GENERALCALL_DISABLE;
    bus.Init.NoStretchMode = I2C_NOSTRETCH_DISABLE;
    if (HAL_I2C_Init(&bus) != HAL_OK) {
        (void)release();
        return -1;
    }
    opened = 1;
    return 0;
}

static int transfer(uint8_t address, uint8_t* data, uint16_t bytes,
                    uint16_t timeout_ms, int read) {
    if (!opened || address < 8 || address > 0x77 || !data || !bytes ||
        !timeout_ms || timeout_ms > 32767 || __get_IPSR() || __get_PRIMASK() ||
        __get_BASEPRI() || !(SysTick->CTRL & SysTick_CTRL_TICKINT_Msk))
        return -1;
    uint16_t device = (uint16_t)(address << 1);
    HAL_StatusTypeDef status =
        read ? HAL_I2C_Master_Receive(&bus, device, data, bytes, timeout_ms)
             : HAL_I2C_Master_Transmit(&bus, device, data, bytes, timeout_ms);
    if (status == HAL_OK)
        return 0;
    if (status == HAL_TIMEOUT || (bus.ErrorCode & HAL_I2C_ERROR_TIMEOUT))
        return -2;
    return (bus.ErrorCode & HAL_I2C_ERROR_AF) ? -3 : -1;
}
int xp_i2c_write(uint8_t address, const uint8_t* data, uint16_t bytes,
                 uint16_t timeout_ms) {
    /* The legacy HAL transmit prototype lacks const, but only reads. */
    return transfer(address, (uint8_t*)data, bytes, timeout_ms, 0);
}
int xp_i2c_read(uint8_t address, uint8_t* data, uint16_t bytes,
                uint16_t timeout_ms) {
    return transfer(address, data, bytes, timeout_ms, 1);
}
int xp_i2c_close(void) {
    if (!opened || __get_IPSR())
        return -1;
    return release();
}
