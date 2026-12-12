#include "xplat_link.h"
#include <stdint.h>
#ifdef USE_FREERTOS
#include "FreeRTOS.h"
#include "task.h"
#endif

#define REG(addr)    (*(volatile uint32_t*)(addr))
#define RCC_AHB2ENR  REG(0x4002104cU)
#define RCC_APB1ENR1 REG(0x40021058U)
#define GPIOA_MODER  REG(0x48000000U)
#define GPIOA_AFRL   REG(0x48000020U)
#define USART2_CR1   REG(0x40004400U)
#define USART2_BRR   REG(0x4000440cU)
#define USART2_ISR   REG(0x4000441cU)
#define USART2_ICR   REG(0x40004420U)
#define USART2_RDR   REG(0x40004424U)
#define USART2_TDR   REG(0x40004428U)

static void uart_init(void) {
    /* Reset clock tree: HSI16 drives APB1; USART2 uses APB1. */
    RCC_AHB2ENR |= 1U;
    (void)RCC_AHB2ENR;
    RCC_APB1ENR1 |= 1U << 17;
    (void)RCC_APB1ENR1;
    GPIOA_AFRL = (GPIOA_AFRL & ~(255U << 8)) | (0x77U << 8);
    GPIOA_MODER = (GPIOA_MODER & ~(15U << 4)) | (10U << 4);
    USART2_BRR = 139U;
    USART2_CR1 = (1U << 3) | (1U << 2) | 1U;
}

#ifdef USE_FREERTOS
static TaskHandle_t service_task;

void USART2_IRQHandler(void) {
    BaseType_t wake = pdFALSE;
    USART2_CR1 &= ~(1U << 5);
    vTaskNotifyGiveFromISR(service_task, &wake);
    portYIELD_FROM_ISR(wake);
}
#endif

static void service(void* argument) {
    xplat_link_rx parser;
    uint8_t payload[32], response[80];
    size_t count, i;
    (void)argument;
    (void)xplat_link_init(&parser, payload, sizeof(payload));
#ifdef USE_FREERTOS
    service_task = xTaskGetCurrentTaskHandle();
    /* USART2 IRQ 38. Library-callable IRQ priority 6, four priority bits. */
    *(volatile uint8_t*)(0xe000e400U + 38U) = 0x60U;
    REG(0xe000e104U) = 1U << 6;
#endif
    for (;;) {
        uint32_t status = USART2_ISR;
        if (status & 15U) {
            (void)USART2_RDR;
            USART2_ICR = status & 15U;
            (void)xplat_link_init(&parser, payload, sizeof(payload));
        } else if (status & (1U << 5)) {
            if (xplat_link_feed(&parser, (uint8_t)USART2_RDR, &count) ==
                XPLAT_LINK_FRAME) {
                size_t len = xplat_link_encode(payload, count, response,
                                               sizeof(response));
                for (i = 0; i < len; ++i) {
                    while (!(USART2_ISR & (1U << 7))) {
                    }
                    USART2_TDR = response[i];
                }
            }
        }
#ifdef USE_FREERTOS
        else {
            /* RXNE is level-sensitive. A byte already waiting causes an IRQ
             * on enable, including a byte received just before we block. */
            USART2_CR1 |= 1U << 5;
            (void)ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        }
#endif
    }
}

int main(void) {
    uart_init();
#ifdef USE_FREERTOS
    static StaticTask_t task;
    static StackType_t stack[256];
    (void)xTaskCreateStatic(service, "link", 256, NULL, tskIDLE_PRIORITY + 1,
                            stack, &task);
    vTaskStartScheduler();
#else
    service(NULL);
#endif
    return 0;
}
