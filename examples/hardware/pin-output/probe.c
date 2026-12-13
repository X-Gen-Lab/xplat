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
    uint32_t terminal = UINT32_MAX;
    if (argc != 3 || strlen(argv[2]) != 1 || !strchr("BCD", argv[2][0]) ||
        elf_read_firmware(argv[1], &image) != 0)
        return 1;
    port = argv[2][0];
    avr = avr_make_mcu_by_name("atmega328p");
    if (!avr || avr_init(avr) != 0)
        return 1;
    avr->frequency = 16000000;
    avr_load_firmware(avr, &image);
    /* avr-libc's startup jumps to exit with main's result still in r25:r24. */
    for (uint32_t i = 0; i < image.symbolcount; ++i)
        if (!strcmp(image.symbol[i]->symbol, "exit") ||
            !strcmp(image.symbol[i]->symbol, "_exit"))
            terminal = image.symbol[i]->addr;
    while (avr->cycle < 10000) {
        if (avr->pc == terminal)
            break;
        int state = avr_run(avr);
        if (state == cpu_Crashed) {
            avr_terminate(avr);
            return 1;
        }
        if (state == cpu_Done)
            break;
    }
    ok = avr->pc == terminal &&
         avr_ioctl(avr, AVR_IOCTL_IOPORT_GETSTATE(port), &pins) == 0;
    if (ok)
        printf("application_exit=%d\n",
               (int16_t)((uint16_t)avr->data[25] << 8 | avr->data[24]));
    if (ok)
        printf("DDR%c=%02x PORT%c=%02x cycles=%llu\n", port, (unsigned)pins.ddr,
               port, (unsigned)pins.port, (unsigned long long)avr->cycle);
    avr_terminate(avr);
    return ok ? 0 : 1;
}
