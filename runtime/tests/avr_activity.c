/* simavr integration test for Timer0 expiry and the PB5 output latch. */
#include <avr_ioport.h>
#include <avr_uart.h>
#include <sim_elf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct {
    uint8_t bytes[16];
    size_t count;
} capture;
static void record(struct avr_irq_t* irq, uint32_t value, void* context) {
    capture* c = context;
    (void)irq;
    if (c->count < sizeof c->bytes)
        c->bytes[c->count] = (uint8_t)value;
    ++c->count;
}
static void advance(avr_t* avr, avr_cycle_count_t cycles) {
    avr_cycle_count_t end = avr->cycle + cycles;
    while (avr->cycle < end) {
        int state = avr_run(avr);
        if (state == cpu_Done || state == cpu_Crashed)
            exit(EXIT_FAILURE);
    }
}
static int probe(avr_t* avr, avr_irq_t* input, capture* c, const uint8_t* bytes,
                 size_t count, int echo, int level) {
    size_t i;
    avr_ioport_state_t pins = {0};
    c->count = 0;
    for (i = 0; i < count; ++i) {
        avr_raise_irq(input, bytes[i]);
        advance(avr, 20000);
    }
    advance(avr, 250000);
    return avr_ioctl(avr, AVR_IOCTL_IOPORT_GETSTATE('B'), &pins) == 0 &&
           (pins.ddr & 32u) && !!(pins.port & 32u) == level &&
           (echo ? c->count == count && memcmp(bytes, c->bytes, count) == 0
                 : c->count == 0);
}
int main(int argc, char** argv) {
    static const uint8_t frame[] = {0x7e, 3,    0x61, 0x62,
                                    0x63, 0x82, 0xca, 0x7e};
    elf_firmware_t image = {0};
    capture c = {0};
    avr_t* avr;
    avr_irq_t* in;
    avr_irq_t* out;
    int ok;
    if (argc != 2 || elf_read_firmware(argv[1], &image))
        return 1;
    avr = avr_make_mcu_by_name("atmega328p");
    if (!avr || avr_init(avr) != 0)
        return 1;
    avr->frequency = 16000000;
    avr_load_firmware(avr, &image);
    in = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_INPUT);
    out = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_OUTPUT);
    if (!in || !out)
        return 1;
    avr_irq_register_notify(out, record, &c);
    advance(avr, 10000);
    ok = probe(avr, in, &c, frame, sizeof(frame), 1, 1) &&
         probe(avr, in, &c, frame, 2, 0, 1);
    advance(avr, 2400000); /* 150 ms without serial input */
    ok = ok && probe(avr, in, &c, frame + 2, sizeof(frame) - 2, 0, 1) &&
         probe(avr, in, &c, frame, sizeof(frame), 1, 0);
    avr_terminate(avr);
    puts(ok ? "PASS Timer0 150 ms stale prefix rejected, PB5 output 1/1/1/0, "
              "echo recovered"
            : "FAIL Timer0, echo or PB5 observation");
    return ok ? 0 : 1;
}
