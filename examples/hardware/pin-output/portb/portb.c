#include "portb.h"
#include <avr/io.h>
#include <util/atomic.h>

void portb_output_write(const portb_binding* binding, int high) {
    uint8_t mask = (uint8_t)(1u << binding->bit);
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        if (high)
            PORTB |= mask;
        else
            PORTB &= (uint8_t)~mask;
    }
}

int portb_output_init(const portb_binding* binding) {
    if (!binding || binding->bit > 7 || binding->pad != 8u + binding->bit ||
        binding->function != 0u)
        return 0;
    portb_output_write(binding, binding->initial_high);
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        DDRB |= (uint8_t)(1u << binding->bit);
    }
    return 1;
}
