#include "xp_mcs51_rom.h"
#include "xplat_crc16.h"

/* On reset, verify program memory before consuming a staged XDATA packet. */
static const XP_ROM_STORAGE uint8_t vector[] = "123456789";
static volatile __data uint16_t word_layout;
volatile __data uint8_t xp_vector_high;
volatile __idata uint8_t xp_vector_low;
volatile __xdata uint8_t xp_test_status;
/* length, expected CRC high and low, then at most 16 wire octets. */
volatile __xdata uint8_t xp_packet[19];

typedef char expected_pointer_widths[(sizeof(xp_rom_ref_t) == 2 &&
                                      sizeof(__data uint8_t*) == 1 &&
                                      sizeof(__idata uint8_t*) == 1 &&
                                      sizeof(__xdata uint8_t*) == 2 &&
                                      sizeof(uint8_t*) == 3)
                                         ? 1
                                         : -1];

static uint16_t check_prefix(xp_rom_ref_t bytes, uint8_t size) {
    uint8_t i;
    uint16_t crc = XPLAT_CRC16_INIT;
    for (i = 0; i < size; ++i) {
        crc = xplat_crc16_octet(crc, xp_rom_read_octet(bytes, i));
    }
    return crc;
}

/* The host model writes the packet after startup has cleared XDATA. */
void xp_test_ready(void) {
    xp_test_status = 1u;
}

void xp_test_halt(void) {
    for (;;) {
    }
}

void main(void) {
    const volatile __data unsigned char* bytes =
        (const volatile __data unsigned char*)&word_layout;
    uint16_t crc = XPLAT_CRC16_INIT;
    uint8_t i;
    uint8_t length;
    word_layout = 0x1234u;
    xp_test_ready();
    length = xp_packet[0];
    if (check_prefix(vector, 9) != 0x29b1u ||
        check_prefix(vector, 8) != 0xa12bu ||
        check_prefix(vector, 0) != 0xffffu || bytes[0] != 0x34u ||
        bytes[1] != 0x12u) {
        xp_test_status = 0xeeu;
    } else if (length > sizeof(xp_packet) - 3u) {
        xp_test_status = 0xe1u;
    } else {
        for (i = 0; i < length; ++i) {
            crc = xplat_crc16_octet(crc, xp_packet[i + 3u]);
        }
        xp_vector_high = (uint8_t)(crc >> 8);
        xp_vector_low = (uint8_t)crc;
        xp_test_status =
            xp_packet[1] == xp_vector_high && xp_packet[2] == xp_vector_low
                ? 0xa5u
                : 0x5au;
    }
    xp_test_halt();
}
