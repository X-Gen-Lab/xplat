/* Run on the host against a composed ATmega328P ELF. */
#include <sim_avr.h>
#include <sim_elf.h>
#include <stdio.h>
#include <string.h>

static int sram_address(const elf_firmware_t* fw, const avr_t* cpu,
                        const char* name, size_t width, uint16_t* address) {
    uint32_t i;
    /* The AVR GNU ELF ABI offsets SRAM by 0x800000. */
    for (i = 0; i < fw->symbolcount; ++i) {
        const avr_symbol_t* symbol = fw->symbol[i];
        if (strcmp(symbol->symbol, name) == 0 && symbol->addr >= 0x800000u) {
            uint32_t offset = symbol->addr - 0x800000u;
            if (offset > cpu->ioend && offset <= cpu->ramend &&
                width <= (size_t)(cpu->ramend - offset) + 1u) {
                *address = (uint16_t)offset;
                return 1;
            }
        }
    }
    fprintf(stderr, "Missing SRAM symbol %s\n", name);
    return 0;
}

int main(int argc, char** argv) {
    elf_firmware_t firmware = {0};
    uint16_t crc_address;
    uint16_t done_address;
    unsigned int crc;
    int ok = 0;
    avr_t* cpu;
    if (argc != 2 || elf_read_firmware(argv[1], &firmware) != 0) {
        fputs("Usage: check-avr app.elf\n", stderr);
        return 1;
    }
    cpu = avr_make_mcu_by_name("atmega328p");
    if (cpu == NULL || avr_init(cpu) != 0) {
        return 1;
    }
    cpu->frequency = 16000000;
    avr_load_firmware(cpu, &firmware);
    if (sram_address(&firmware, cpu, "xplat_example_complete", 1,
                     &done_address) &&
        sram_address(&firmware, cpu, "xplat_example_crc", 2, &crc_address)) {
        while (cpu->cycle < 100000 && cpu->data[done_address] == 0) {
            int state = avr_run(cpu);
            if (state == cpu_Done || state == cpu_Crashed) {
                break;
            }
        }
        crc = cpu->data[crc_address] |
              ((unsigned int)cpu->data[crc_address + 1] << 8);
        ok = cpu->data[done_address] == 1 && crc == 0xe3b3u;
        printf("ATmega328P complete=%u crc=0x%04x cycles=%llu\n",
               (unsigned int)cpu->data[done_address], crc,
               (unsigned long long)cpu->cycle);
    }
    avr_terminate(cpu);
    return ok ? 0 : 1;
}
