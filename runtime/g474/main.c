#include "FreeRTOS.h"
#include "session.h"
#include "task.h"

#define R32(a)      (*(volatile uint32_t*)(a))
#define GPIOA_MODER R32(0x48000000u)
#define GPIOA_AFRL  R32(0x48000020u)
#define GPIOA_BSRR  R32(0x48000018u)
#define USART2_CR1  R32(0x40004400u)
#define USART2_ISR  R32(0x4000441cu)
#define USART2_ICR  R32(0x40004420u)
#define USART2_RDR  R32(0x40004424u)
#define USART2_TDR  R32(0x40004428u)
enum { RX_READY = 1u << 5, TX_READY = 1u << 7 };
struct rt_port {
    uint8_t unused;
};
static TaskHandle_t worker;

#if configTICK_RATE_HZ != 1000U
#error This target uses one millisecond per FreeRTOS tick.
#endif
uint32_t rt_now_ms(rt_port* p) {
    (void)p;
    return (uint32_t)xTaskGetTickCount();
}
void rt_gpio_write(rt_port* p, int level) {
    (void)p;
    GPIOA_BSRR = level ? (1u << 5) : (1u << 21);
}
rt_io rt_read(rt_port* p, uint8_t* octet) {
    uint32_t status = USART2_ISR;
    (void)p;
    if (status & 15u) {
        (void)USART2_RDR;
        USART2_ICR = status & 15u;
        return RT_LOST;
    }
    if (!(status & RX_READY))
        return RT_WAIT;
    *octet = (uint8_t)USART2_RDR;
    return RT_OK;
}
rt_io rt_write(rt_port* p, uint8_t octet) {
    (void)p;
    if (!(USART2_ISR & TX_READY))
        return RT_WAIT;
    USART2_TDR = octet;
    return RT_OK;
}
void USART2_IRQHandler(void) {
    BaseType_t woken = pdFALSE;
    USART2_CR1 &= ~(uint32_t)(RX_READY | TX_READY);
    vTaskNotifyGiveFromISR(worker, &woken);
    portYIELD_FROM_ISR(woken);
}
static void run(void* arg) {
    rt_port p = {0};
    rt_session s;
    uint8_t rx[32], tx[72];
    (void)arg;
    rt_session_init(&s, rx, sizeof rx, tx, sizeof tx);
    worker = xTaskGetCurrentTaskHandle();
    *(volatile uint8_t*)(0xe000e400u + 38u) = 0x60u;
    R32(0xe000e104u) = 1u << 6;
    for (;;) {
        if (rt_step(&s, &p, 16) == RT_WAIT) {
            /* RXNE and TXE are level-triggered. Arm and select the direction
             * atomically against the ISR. A notification before take is
             * retained. */
            taskENTER_CRITICAL();
            USART2_CR1 = (USART2_CR1 & ~(uint32_t)(RX_READY | TX_READY)) |
                         (s.tx_left ? TX_READY : RX_READY);
            taskEXIT_CRITICAL();
            (void)ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(RT_IDLE_MS));
        }
    }
}
int main(void) {
    static StaticTask_t control;
    static StackType_t stack[256];
    R32(0x4002104cu) |= 1u;
    (void)R32(0x4002104cu);
    R32(0x40021058u) |= 1u << 17;
    (void)R32(0x40021058u);
    /* PA2/3 use USART2 AF7; PA5 is the board LED. */
    GPIOA_AFRL = (GPIOA_AFRL & ~(255u << 8)) | (0x77u << 8);
    GPIOA_MODER =
        (GPIOA_MODER & ~((15u << 4) | (3u << 10))) | (10u << 4) | (1u << 10);
    GPIOA_BSRR = 1u << 21;
    R32(0x4000440cu) = 139u;
    USART2_CR1 = (1u << 3) | (1u << 2) | 1u;
    if (xTaskCreateStatic(run, "link", 256, NULL, tskIDLE_PRIORITY + 1, stack,
                          &control)) {
        vTaskStartScheduler();
    }
    for (;;) {
    }
}
