#ifndef TEST_COOPERATIVE_CLOCK
#define TEST_COOPERATIVE_CLOCK
#include <stdint.h>
#define HAL_TICK_FREQ_1KHZ       1u
#define SysTick_CTRL_TICKINT_Msk 2u
typedef struct {
    uint32_t CTRL;
} counter;
extern counter* SysTick;
extern uint32_t tick;
extern unsigned masked, ipsr;
static inline unsigned __get_IPSR(void) {
    return ipsr;
}
static inline unsigned __get_PRIMASK(void) {
    return masked;
}
static inline unsigned HAL_GetTickFreq(void) {
    return 1;
}
static inline uint32_t HAL_GetTick(void) {
    return tick;
}
static inline void __disable_irq(void) {
    masked = 1;
}
static inline void __enable_irq(void) {
    masked = 0;
}
static inline void __WFI(void) {
    ++tick;
}
#define __DSB() ((void)0)
#endif
