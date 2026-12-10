#ifndef PRODUCT_PORTB_H
#define PRODUCT_PORTB_H
#include <stdint.h>

/** Static configuration for an ATmega328P PORTB output in this board package.
 */
typedef struct {
    uint8_t bit, pad, function, initial_high;
} portb_binding;

/** Set the latch before enabling the output. Call once during board startup. */
int portb_output_init(const portb_binding* binding);
/** Set the logical level of an initialized output from the main loop. */
void portb_output_write(const portb_binding* binding, int high);
#endif
