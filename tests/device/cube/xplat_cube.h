#ifndef XPLAT_TEST_OUTPUT_HAL_H
#define XPLAT_TEST_OUTPUT_HAL_H
/* Host call-order probe only. All six device builds use the real Cube API. */
#include <assert.h>
#include <stdint.h>
typedef struct {
    unsigned Pin, Mode, Pull, Speed;
} GPIO_InitTypeDef;
enum {
    GPIOA = 1,
    GPIO_PIN_5 = 32,
    GPIO_MODE_OUTPUT_PP = 4,
    GPIO_NOPULL = 0,
    GPIO_SPEED_FREQ_LOW = 16,
    GPIO_PIN_SET = 1,
    GPIO_PIN_RESET = 0
};
extern int ipsr, clock_on, latch, configured;
static inline unsigned __get_IPSR(void) {
    return ipsr;
}
#define __HAL_RCC_GPIOA_CLK_ENABLE() (clock_on = 1)
static inline void HAL_GPIO_WritePin(unsigned port, unsigned pin, int level) {
    assert(clock_on && port == GPIOA && pin == GPIO_PIN_5);
    assert(!level || configured);
    latch = level;
}
static inline void HAL_GPIO_Init(unsigned port, const GPIO_InitTypeDef* init) {
    assert(!configured && latch == 0 && port == GPIOA);
    assert(init->Pin == GPIO_PIN_5 && init->Mode == GPIO_MODE_OUTPUT_PP);
    assert(init->Pull == GPIO_NOPULL && init->Speed == GPIO_SPEED_FREQ_LOW);
    configured = 1;
}
static inline void HAL_GPIO_DeInit(unsigned port, unsigned pin) {
    assert(port == GPIOA && pin == GPIO_PIN_5 && configured && !latch);
    configured = 0;
}
#endif
