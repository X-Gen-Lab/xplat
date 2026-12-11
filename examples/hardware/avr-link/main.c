#include "xplat_link.h"
#include <avr/io.h>
#include <util/setbaud.h>

enum { PAYLOAD_LIMIT = 16, WIRE_LIMIT = 2 + 2 * (1 + PAYLOAD_LIMIT + 2) };

static xplat_link_rx receiver;
static uint8_t payload[PAYLOAD_LIMIT];
static uint8_t response[WIRE_LIMIT];

static void uart_init(void) {
    UBRR0H = UBRRH_VALUE;
    UBRR0L = UBRRL_VALUE;
    UCSR0A = USE_2X ? _BV(U2X0) : 0;
    UCSR0C = _BV(UCSZ01) | _BV(UCSZ00);
    UCSR0B = _BV(RXEN0) | _BV(TXEN0);
}

static void reply(size_t length) {
    size_t count =
        xplat_link_encode(payload, length, response, sizeof response);
    size_t i;
    for (i = 0; i < count; ++i) {
        while ((UCSR0A & _BV(UDRE0)) == 0) {
        }
        UDR0 = response[i];
    }
}

int main(void) {
    uart_init();
    xplat_link_init(&receiver, payload, sizeof payload);
    for (;;) {
        uint8_t status = UCSR0A;
        if ((status & _BV(RXC0)) != 0) {
            /* Error flags belong to the character at the head of the RX FIFO.
             */
            uint8_t octet = UDR0;
            size_t length;
            if (status & (_BV(FE0) | _BV(DOR0) | _BV(UPE0))) {
                xplat_link_init(&receiver, payload, sizeof payload);
            } else if (xplat_link_feed(&receiver, octet, &length) ==
                       XPLAT_LINK_FRAME) {
                reply(length);
            }
        }
    }
}
