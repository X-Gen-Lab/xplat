#include "xp_uart_binding.h"

#define REG32(address) (*(volatile uint32_t*)(uintptr_t)(address))

/* NUCLEO-G474RE engineering routes use GPIOA and the reset HSI16 clocks. */
#define G4_RCC_ADDRESS   0x40021000UL
#define G4_GPIOA_ADDRESS 0x48000000UL

static uint32_t usart_base(uint_least16_t selector) {
    if (selector == 1U) {
        return 0x40013800UL;
    }
    return selector == 2U ? 0x40004400UL : 0U;
}

static void configure_gpio(unsigned int pin, unsigned int function) {
    uint32_t shift = pin * 2U;
    uint32_t af_shift = (pin % 8U) * 4U;
    uint32_t afr = G4_GPIOA_ADDRESS + 0x20U + 4U * (pin / 8U);
    REG32(afr) =
        (REG32(afr) & ~(15UL << af_shift)) | ((uint32_t)function << af_shift);
    REG32(G4_GPIOA_ADDRESS) =
        (REG32(G4_GPIOA_ADDRESS) & ~(3UL << shift)) | (2UL << shift);
}

int xp_uart_configure(const xp_uart_binding* device) {
    uint32_t base;
    uint32_t gate;
    uint32_t mask;
    if (device == 0 || device->tx_pin > 15U || device->rx_pin > 15U ||
        device->tx_pin == device->rx_pin || device->function > 15U ||
        device->divisor < 16U || device->baudrate == 0U) {
        return 0;
    }
    base = usart_base(device->selector);
    if (base == 0U) {
        return 0;
    }
    REG32(G4_RCC_ADDRESS + 0x4CU) |= 1U;
    (void)REG32(G4_RCC_ADDRESS + 0x4CU);
    gate = G4_RCC_ADDRESS + (device->selector == 1U ? 0x60U : 0x58U);
    mask = device->selector == 1U ? (1UL << 14) : (1UL << 17);
    REG32(gate) |= mask;
    (void)REG32(gate);
    configure_gpio(device->tx_pin, device->function);
    configure_gpio(device->rx_pin, device->function);
    REG32(base) = 0U;
    REG32(base + 0x04U) = 0U;
    REG32(base + 0x08U) = 0U;
    REG32(base + 0x0CU) = device->divisor;
    REG32(base) = (1UL << 3) | (1UL << 2) | 1U;
    return 1;
}

int xp_uart_try_write(const xp_uart_binding* device, uint8_t byte) {
    uint32_t base;
    if (device == 0) {
        return 0;
    }
    base = usart_base(device->selector);
    if (!base || !(REG32(base + 0x1CU) & (1UL << 7))) {
        return 0;
    }
    REG32(base + 0x28U) = byte;
    return 1;
}
