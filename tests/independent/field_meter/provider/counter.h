#ifndef FIELD_COUNTER_H
#define FIELD_COUNTER_H

#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint32_t selector;
    uint32_t pin;
    uint32_t function;
    uint32_t clock_hz;
    uint32_t scale;
} field_counter;

int field_counter_init(const field_counter* counter);
long field_counter_measure(const field_counter* counter, FILE* samples);

#endif
