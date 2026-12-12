#include "xp_output.h"
#include <stdint.h>

extern unsigned constructor_value(void);

volatile uint32_t xp_result;
static volatile uint32_t initial = 37;
static volatile uint32_t samples[8] __attribute__((section(".dma")));
static volatile uint32_t last_start __attribute__((section(".noinit")));

__attribute__((section(".ramfunc"), noinline)) static uint32_t
sample(uint32_t value) {
    return value + 1;
}

int main(void) {
    if (initial != 37 || xp_result || constructor_value() != 41)
        return -1;
    samples[0] = sample(constructor_value());
    last_start = initial;
    if (xp_output_open() || xp_output_write(1) || xp_output_close())
        return -2;
    xp_result = samples[0];
    for (;;) {
    }
}
