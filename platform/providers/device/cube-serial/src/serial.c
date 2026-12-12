#include "xp_serial.h"
#include "xplat_cube.h"

static UART_HandleTypeDef line;
static unsigned opened;

static int task_context(void) {
    if (__get_IPSR() || __get_PRIMASK())
        return 0;
#if !defined(__ARM_ARCH_6M__)
    if (__get_BASEPRI())
        return 0;
#endif
    unsigned enabled = SysTick_CTRL_ENABLE_Msk | SysTick_CTRL_TICKINT_Msk;
    return (SysTick->CTRL & enabled) == enabled;
}

static int release_line(void) {
    HAL_StatusTypeDef status = HAL_UART_DeInit(&line);
    __HAL_RCC_USART2_FORCE_RESET();
    __HAL_RCC_USART2_RELEASE_RESET();
    __HAL_RCC_USART2_CLK_DISABLE();
    HAL_GPIO_DeInit(GPIOA, GPIO_PIN_2 | GPIO_PIN_3);
    opened = 0;
    return status == HAL_OK ? 0 : -1;
}

int xp_serial_open(uint32_t baud) {
    if (opened || (baud != 9600 && baud != 57600 && baud != 115200) ||
        !task_context())
        return -1;
    GPIO_InitTypeDef pad = {0};
    pad.Mode = GPIO_MODE_AF_PP;
    pad.Speed = GPIO_SPEED_FREQ_HIGH;
    pad.Pull = GPIO_PULLUP;
    __HAL_RCC_GPIOA_CLK_ENABLE();
#ifdef AFIO_MAPR_USART2_REMAP
    __HAL_RCC_AFIO_CLK_ENABLE();
    if (AFIO->MAPR & AFIO_MAPR_USART2_REMAP)
        return -1;
    pad.Pin = GPIO_PIN_2;
    HAL_GPIO_Init(GPIOA, &pad);
    pad.Mode = GPIO_MODE_INPUT;
    pad.Pin = GPIO_PIN_3;
#else
    pad.Pin = GPIO_PIN_2 | GPIO_PIN_3;
#if defined(GPIO_AF7_USART2)
    pad.Alternate = GPIO_AF7_USART2;
#elif defined(GPIO_AF1_USART2)
    pad.Alternate = GPIO_AF1_USART2;
#else
#error "Unsupported USART2 routing"
#endif
#endif
    HAL_GPIO_Init(GPIOA, &pad);
    __HAL_RCC_USART2_CLK_ENABLE();
    line = (UART_HandleTypeDef){0};
    line.Instance = USART2;
    line.Init.BaudRate = baud;
    line.Init.WordLength = UART_WORDLENGTH_8B;
    line.Init.StopBits = UART_STOPBITS_1;
    line.Init.Parity = UART_PARITY_NONE;
    line.Init.Mode = UART_MODE_TX_RX;
    line.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    line.Init.OverSampling = UART_OVERSAMPLING_16;
#ifdef UART_PRESCALER_DIV1
    line.Init.ClockPrescaler = UART_PRESCALER_DIV1;
#endif
    if (HAL_UART_Init(&line) != HAL_OK) {
        (void)release_line();
        return -1;
    }
    opened = 1;
    return 0;
}

int xp_serial_try_read(uint8_t* octet) {
    if (!opened || !octet || __get_IPSR())
        return -1;
    const uint32_t errors =
        UART_FLAG_ORE | UART_FLAG_FE | UART_FLAG_NE | UART_FLAG_PE;
#ifdef UART_CLEAR_OREF
    uint32_t status = USART2->ISR;
    if (status & errors) {
        if (status & UART_FLAG_RXNE)
            (void)USART2->RDR;
        USART2->ICR =
            UART_CLEAR_OREF | UART_CLEAR_FEF | UART_CLEAR_NEF | UART_CLEAR_PEF;
        return -1;
    }
    if (!(status & UART_FLAG_RXNE))
        return 0;
    *octet = (uint8_t)USART2->RDR;
#else
    /* Legacy IP clears error flags with the SR then DR read sequence. */
    uint32_t status = USART2->SR;
    if (status & errors) {
        (void)USART2->DR;
        return -1;
    }
    if (!(status & UART_FLAG_RXNE))
        return 0;
    *octet = (uint8_t)USART2->DR;
#endif
    return 1;
}

int xp_serial_try_write(uint8_t octet) {
    if (!opened || __get_IPSR())
        return -1;
    if (!__HAL_UART_GET_FLAG(&line, UART_FLAG_TXE))
        return 0;
#ifdef UART_CLEAR_OREF
    USART2->TDR = octet;
#else
    USART2->DR = octet;
#endif
    return 1;
}

int xp_serial_send(const uint8_t* data, uint16_t bytes, uint16_t timeout_ms) {
    if (!opened || !data || !bytes || !timeout_ms || timeout_ms > 32767 ||
        !task_context())
        return -1;
    return HAL_UART_Transmit(&line, data, bytes, timeout_ms) == HAL_OK ? 0 : -1;
}

int xp_serial_receive(uint8_t* data, uint16_t bytes, uint16_t timeout_ms) {
    if (!opened || !data || !bytes || !timeout_ms || timeout_ms > 32767 ||
        !task_context())
        return -1;
    uint32_t start = HAL_GetTick();
    for (uint16_t i = 0; i < bytes;) {
        if (HAL_GetTick() - start >= timeout_ms)
            return -1;
        int status = xp_serial_try_read(&data[i]);
        if (status < 0)
            return -1;
        i += (uint16_t)status;
    }
    return 0;
}

int xp_serial_close(void) {
    if (!opened || __get_IPSR())
        return -1;
    return release_line();
}
