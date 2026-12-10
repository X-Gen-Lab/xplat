/* Observe the target ELF through AVR PORTB registers in simavr. */
#include <avr_ioport.h>
#include <sim_elf.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char** argv) {
    elf_firmware_t image = {0};
    avr_ioport_state_t pins = {0};
    avr_t* avr;
    const uint8_t outputs = (1u << 1) | (1u << 5);
    uint8_t expected;
    int ok;
    if (argc != 3 || (strcmp(argv[2], "low") && strcmp(argv[2], "high")) ||
        elf_read_firmware(argv[1], &image) != 0)
        return 1;
    expected = (uint8_t)(strcmp(argv[2], "high") == 0 ? outputs : (1u << 1));
    avr = avr_make_mcu_by_name("atmega328p");
    if (!avr || avr_init(avr) != 0)
        return 1;
    avr->frequency = 16000000;
    avr_load_firmware(avr, &image);
    while (avr->cycle < 10000) {
        int state = avr_run(avr);
        if (state == cpu_Done || state == cpu_Crashed)
            break;
    }
    ok = avr_ioctl(avr, AVR_IOCTL_IOPORT_GETSTATE('B'), &pins) == 0 &&
         pins.ddr == outputs && pins.port == expected;
    printf("ATmega328P simavr DDRB=%02x PORTB=%02x\n", (unsigned)pins.ddr,
           (unsigned)pins.port);
    avr_terminate(avr);
    return ok ? 0 : 1;
}
