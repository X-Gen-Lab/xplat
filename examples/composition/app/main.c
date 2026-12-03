#include "telemetry_reading.h"

/* On MCU, a debugger or simulator can read these after main finishes. */
volatile uint16_t xplat_example_crc;
volatile uint8_t xplat_example_complete;

int main(void) {
    xplat_example_crc = telemetry_reading_crc(0x1234u, 0x7e01u);
    xplat_example_complete = 1;
    /* Wire bytes 34 12 01 7e give the CRC-16/IBM-3740 checksum 0xe3b3. */
    return xplat_example_crc == 0xe3b3u ? 0 : 1;
}
