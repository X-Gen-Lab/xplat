#include "rt_execution.h"
#include "rt_gpio.h"
#include "rt_stream.h"
#include "rt_time.h"
#include "rt_uart.h"
#include <avr/interrupt.h>
#include <avr/io.h>
#include <util/atomic.h>
#if F_CPU != 16000000UL
#error "runtime.avr requires a 16 MHz CPU clock for its millisecond timer"
#endif
#ifndef BAUD
#define BAUD 9600
#endif
#include <util/setbaud.h>

struct rt_port {
    uint8_t unused;
};
static volatile uint32_t milliseconds;
ISR(TIMER0_COMPA_vect) {
    ++milliseconds;
}
uint32_t rt_now_ms(rt_port* port) {
    uint32_t snapshot;
    (void)port;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        snapshot = milliseconds;
    }
    return snapshot;
}
void rt_gpio_write(rt_port* port, int level) {
    (void)port;
    if (level)
        PORTB |= _BV(PORTB5);
    else
        PORTB &= (uint8_t)~_BV(PORTB5);
}
rt_io rt_read(rt_port* port, uint8_t* octet) {
    uint8_t status = UCSR0A;
    (void)port;
    if (!(status & _BV(RXC0)))
        return RT_WAIT;
    *octet = UDR0;
    return status & (_BV(FE0) | _BV(DOR0) | _BV(UPE0)) ? RT_LOST : RT_OK;
}
rt_io rt_write(rt_port* port, uint8_t octet) {
    (void)port;
    if (!(UCSR0A & _BV(UDRE0)))
        return RT_WAIT;
    UDR0 = octet;
    return RT_OK;
}
rt_uart_status rt_uart_configure(rt_port* port, const rt_uart_line* line) {
    if (!port || !line)
        return RT_UART_INVALID;
    if (line->baud != BAUD || line->data_bits != 8 ||
        line->parity != RT_PARITY_NONE || line->stop_bits != 1)
        return RT_UART_UNSUPPORTED;
    UBRR0H = UBRRH_VALUE;
    UBRR0L = UBRRL_VALUE;
    UCSR0A = USE_2X ? _BV(U2X0) : 0;
    UCSR0C = _BV(UCSZ01) | _BV(UCSZ00);
    UCSR0B = _BV(RXEN0) | _BV(TXEN0);
    return RT_UART_APPLIED;
}
int rt_execute(rt_work_fn work, void* context, uint16_t idle_ms) {
    rt_port port = {0};
    const rt_uart_line line = {BAUD, 8, RT_PARITY_NONE, 1};
    if (!work || !idle_ms || idle_ms > 32767)
        return 1;
    if (rt_uart_configure(&port, &line) != RT_UART_APPLIED)
        return 1;
    DDRB |= _BV(DDB5);
    rt_gpio_write(&port, 0);
    /* Timer0 at 16 MHz / 64 / 250 => exactly 1 kHz in CTC mode. */
    OCR0A = 249;
    TCCR0A = _BV(WGM01);
    TCNT0 = 0;
    TIMSK0 = _BV(OCIE0A);
    TCCR0B = _BV(CS01) | _BV(CS00);
    sei();
    for (;;) {
        rt_interest next = work(context, &port);
        if (next == RT_WORK_DONE || next == RT_WORK_FAILED)
            return next == RT_WORK_FAILED;
    }
}
