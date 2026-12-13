#include <stdint.h>

typedef void (*handler_t)(void);
static const handler_t vectors[128];
extern uint32_t _sdata, _edata, _ldata, _sbss, _ebss, _stack_top;
extern int main(void);
volatile unsigned xp_app_state;
volatile int return_code;

static void halt(void) {
    for (;;) {
    }
}
void Reset_Handler(void) {
    volatile uint32_t* dst;
    const uint32_t* src = &_ldata;
    for (dst = &_sdata; dst < &_edata; ++dst)
        *dst = *src++;
    for (dst = &_sbss; dst < &_ebss; ++dst)
        *dst = 0;
    *(volatile uint32_t*)0xe000ed08U = (uint32_t)(uintptr_t)vectors;
    __asm volatile("dsb\n\tisb" ::: "memory");
    xp_app_state = 1;
    return_code = main();
    xp_app_state = 2;
    halt();
}

#ifdef USE_FREERTOS
extern void vPortSVCHandler(void), xPortPendSVHandler(void),
    xPortSysTickHandler(void);
extern void USART2_IRQHandler(void);
#define UART_IRQ USART2_IRQHandler
#define SVC      vPortSVCHandler
#define PEND     xPortPendSVHandler
#define TICK     xPortSysTickHandler
#else
#define UART_IRQ halt
#define SVC      halt
#define PEND     halt
#define TICK     halt
#endif

__attribute__((section(".vectors"), used,
               aligned(512))) static const handler_t vectors[128] = {
    [0] = (handler_t)&_stack_top,
    [1] = Reset_Handler,
    [2 ... 10] = halt,
    [11] = SVC,
    [12 ... 13] = halt,
    [14] = PEND,
    [15] = TICK,
    [16 ... 53] = halt,
    [54] = UART_IRQ,
    [55 ... 127] = halt};
