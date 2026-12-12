#ifndef XPLAT_RT_UART_H
#define XPLAT_RT_UART_H
#include "rt_status.h"
#include <stdint.h>

/** \file rt_uart.h
 * Configure one exclusively owned physical UART in initialization context.
 * The line tuple is borrowed for this call only. Unsupported settings leave
 * hardware untouched. Each board provider documents and tests its tuples.
 * Call before enabling RX/TX interrupt ownership or starting a transfer.
 */
typedef enum { RT_PARITY_NONE, RT_PARITY_EVEN, RT_PARITY_ODD } rt_parity;
typedef struct {
    uint32_t baud;
    uint8_t data_bits;
    rt_parity parity;
    uint8_t stop_bits;
} rt_uart_line;
typedef enum {
    RT_UART_APPLIED,
    RT_UART_INVALID,
    RT_UART_UNSUPPORTED
} rt_uart_status;

/** \brief Apply a supported line configuration and enable the port. */
rt_uart_status rt_uart_configure(rt_port* port, const rt_uart_line* line);
#endif
