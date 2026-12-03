#include "session.h"
#include <avr/interrupt.h>
#include <avr/io.h>
#include <util/atomic.h>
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
int main(void) {
    static rt_session session;
    static uint8_t rx[16], tx[40];
    rt_port port = {0};
    /* USART0 uses PD0/PD1; PB5 is the active-high frame activity indicator. */
    UBRR0H = UBRRH_VALUE;
    UBRR0L = UBRRL_VALUE;
    UCSR0A = USE_2X ? _BV(U2X0) : 0;
    UCSR0C = _BV(UCSZ01) | _BV(UCSZ00);
    UCSR0B = _BV(RXEN0) | _BV(TXEN0);
    DDRB |= _BV(DDB5);
    rt_gpio_write(&port, 0);
    /* Timer0 at 16 MHz / 64 / 250 => exactly 1 kHz in CTC mode. */
    OCR0A = 249;
    TCCR0A = _BV(WGM01);
    TCNT0 = 0;
    TIMSK0 = _BV(OCIE0A);
    TCCR0B = _BV(CS01) | _BV(CS00);
    rt_session_init(&session, rx, sizeof(rx), tx, sizeof(tx));
    sei();
    for (;;) {
        rt_step(&session, &port, 8);
    }
}
