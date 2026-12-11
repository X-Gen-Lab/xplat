#include <avr/io.h>
#include <stdio.h>
#include <util/setbaud.h>
#include "contract_report.h"

int xplat_contracts_main(void);

static int uart_put(char c, FILE *stream)
{
    (void)stream;
    while ((UCSR0A & _BV(UDRE0)) == 0) {
    }
    UDR0 = (uint8_t)c;
    return 0;
}

static FILE log_stream = FDEV_SETUP_STREAM(uart_put, NULL, _FDEV_SETUP_WRITE);

void avr_contract_fail(void)
{
    uart_put((char)0xf1u, &log_stream);
    for (;;) {
    }
}

int main(void)
{
    UBRR0H = UBRRH_VALUE;
    UBRR0L = UBRRL_VALUE;
    UCSR0A = USE_2X ? _BV(U2X0) : 0;
    UCSR0B = _BV(TXEN0);
    UCSR0C = _BV(UCSZ01) | _BV(UCSZ00);
    stdout = &log_stream;
    if (xplat_contracts_main() != 0) {
        avr_contract_fail();
    }
    uart_put((char)0xa5u, &log_stream);
    for (;;) {
    }
}
