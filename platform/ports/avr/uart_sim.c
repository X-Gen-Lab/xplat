#include <avr_uart.h>
#include <sim_avr.h>
#include <sim_elf.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    uint8_t bytes[64];
    size_t count;
    uint8_t latest;
} recording;

static void on_byte(struct avr_irq_t* irq, uint32_t value, void* context) {
    recording* out = context;
    (void)irq;
    out->latest = (uint8_t)value;
    if (out->count < sizeof out->bytes) {
        out->bytes[out->count] = (uint8_t)value;
    }
    ++out->count;
}

static int advance(avr_t* avr, avr_cycle_count_t delta) {
    avr_cycle_count_t end = avr->cycle + delta;
    while (avr->cycle < end) {
        int state = avr_run(avr);
        if (state == cpu_Done || state == cpu_Crashed) {
            return 0;
        }
    }
    return 1;
}

static int capture(avr_t* avr, avr_irq_t* input, recording* out,
                   const uint8_t* frame, size_t length,
                   avr_cycle_count_t settle) {
    size_t i;
    out->count = 0;
    for (i = 0; i < length; ++i) {
        avr_raise_irq(input, frame[i]);
        if (!advance(avr, 20000)) {
            return 0;
        }
    }
    return advance(avr, settle) && out->count <= sizeof out->bytes;
}

static int exchange(avr_t* avr, avr_irq_t* input, recording* out,
                    const uint8_t* frame, size_t length, int expect_echo) {
    if (!capture(avr, input, out, frame, length, 250000)) {
        return 0;
    }
    if (expect_echo) {
        return out->count == length && memcmp(frame, out->bytes, length) == 0;
    }
    return out->count == 0;
}

/* Each record has a big-endian length and payload. Timed replay prefixes
 * the length with a big-endian settling interval in milliseconds. */
static int replay(avr_t* avr, avr_irq_t* input, recording* out, int timed) {
    uint8_t wire[518]; /* Maximum encoded v1 frame, including delimiters. */
    int first;
    int seen = 0;
    while ((first = getchar()) != EOF) {
        int second = getchar();
        size_t length;
        size_t i;
        avr_cycle_count_t settle = 250000;
        if (timed) {
            unsigned milliseconds;
            if (second == EOF)
                return 0;
            milliseconds = ((unsigned)first << 8) | (unsigned)second;
            if (milliseconds == 0 || milliseconds > 2000)
                return 0;
            settle = (avr_cycle_count_t)milliseconds * 16000u;
            first = getchar();
            second = getchar();
            if (first == EOF)
                return 0;
        }
        if (second == EOF) {
            return 0;
        }
        length = ((size_t)first << 8) | (unsigned)second;
        if (length == 0 || length > sizeof wire ||
            fread(wire, 1, length, stdin) != length ||
            !capture(avr, input, out, wire, length, settle)) {
            return 0;
        }
        fputs("capture ", stdout);
        for (i = 0; i < out->count; ++i) {
            printf("%02x", (unsigned)out->bytes[i]);
        }
        putchar('\n');
        seen = 1;
    }
    return seen && !ferror(stdin);
}

int main(int argc, char** argv) {
    static const uint8_t corrupt[] = {0x7e, 0x00, 0xe1, 0xf1, 0x7e};
    static const uint8_t empty[] = {0x7e, 0x00, 0xe1, 0xf0, 0x7e};
    static const uint8_t escaped[] = {0x7e, 0x02, 0x7d, 0x5d, 0x7d,
                                      0x5e, 0x43, 0xa0, 0x7e};
    elf_firmware_t fw = {0};
    recording out = {0};
    int contracts = argc == 3 && strcmp(argv[2], "--contracts") == 0;
    int timed = argc == 3 && strcmp(argv[2], "--timed-replay") == 0;
    int replay_mode = argc == 3 && (timed || strcmp(argv[2], "--replay") == 0);
    uint32_t flags = 0;
    int ok = 0;
    avr_t* avr;
    avr_irq_t* input;
    avr_irq_t* output;
    if ((argc != 2 && !contracts && !replay_mode) ||
        elf_read_firmware(argv[1], &fw) != 0) {
        return 1;
    }
    avr = avr_make_mcu_by_name("atmega328p");
    if (avr == NULL || avr_init(avr) != 0) {
        return 1;
    }
    avr->frequency = 16000000;
    avr_load_firmware(avr, &fw);
    avr_ioctl(avr, AVR_IOCTL_UART_SET_FLAGS('0'), &flags);
    input = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_INPUT);
    output = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_OUTPUT);
    if (input && output) {
        avr_irq_register_notify(output, on_byte, &out);
        if (contracts) {
            while (avr->cycle < 100000000 && out.latest != 0xa5 &&
                   out.latest != 0xf1) {
                if (!advance(avr, 2000)) {
                    break;
                }
            }
            ok = out.latest == 0xa5;
        } else if (replay_mode) {
            ok = advance(avr, 5000) && replay(avr, input, &out, timed);
        } else {
            ok = advance(avr, 5000) &&
                 exchange(avr, input, &out, corrupt, sizeof corrupt, 0) &&
                 exchange(avr, input, &out, empty, sizeof empty, 1) &&
                 exchange(avr, input, &out, escaped, sizeof escaped, 1);
        }
    }
    printf("Simulated %llu CPU cycles\n", (unsigned long long)avr->cycle);
    avr_terminate(avr);
    if (contracts) {
        puts(ok ? "PASS shared platform/sdk/tests/link_contracts.c on ATmega328P"
                : "FAIL target contracts");
    } else if (replay_mode) {
        puts(ok ? "Completed USART0 replay" : "Failed USART0 replay");
    } else {
        puts(ok ? "PASS USART0 CRC rejection, recovery and escaped binary echo"
                : "FAIL USART0 response");
    }
    return ok ? 0 : 1;
}
