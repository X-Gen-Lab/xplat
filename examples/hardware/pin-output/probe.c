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
    char port;
    int ok;
    if (argc != 3 || strlen(argv[2]) != 1 || !strchr("BCD", argv[2][0]) ||
        elf_read_firmware(argv[1], &image) != 0)
        return 1;
    port = argv[2][0];
    avr = avr_make_mcu_by_name("atmega328p");
    if (!avr || avr_init(avr) != 0)
        return 1;
    avr->frequency = 16000000;
    avr_load_firmware(avr, &image);
    while (avr->cycle < 10000) {
        int state = avr_run(avr);
        if (state == cpu_Crashed) {
            avr_terminate(avr);
            return 1;
        }
        if (state == cpu_Done)
            break;
    }
    ok = avr_ioctl(avr, AVR_IOCTL_IOPORT_GETSTATE(port), &pins) == 0;
    if (ok)
        printf("DDR%c=%02x PORT%c=%02x cycles=%llu\n", port, (unsigned)pins.ddr,
               port, (unsigned)pins.port, (unsigned long long)avr->cycle);
    avr_terminate(avr);
    return ok ? 0 : 1;
}
