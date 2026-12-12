#include "gateway.h"
#include "transport.h"
#include "xplat_checksum_crc16.h"
#include "xplat_velocity.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

/* The final two bytes belong to the local transport, outside XLink Compact.
 * Only the signed linear measurement is forwarded as a telemetry word.
 */
static bool decode(const uint8_t* input, size_t length,
                   xplat_velocity_t* sample) {
    uint16_t crc = XPLAT_CHECKSUM_CRC16_INIT;
    return length == 10 && xplat_checksum_crc16_update(&crc, input, 8) &&
           input[8] == (uint8_t)(crc >> 8) && input[9] == (uint8_t)crc &&
           xplat_velocity_decode(input, 8, sample);
}

int main(int argc, char** argv) {
    xplat_velocity_t velocity;
    if (argc == 1) {
        uint8_t record[] = {4, 3, 2, 1, 0x38, 0xff, 0x2c, 1, 0xf2, 0x23};
        if (!decode(record, sizeof record, &velocity) ||
            velocity.sequence != 0x01020304 || velocity.linear != -200 ||
            velocity.angular != 300)
            return 1;
        record[9] ^= 1;
        return decode(record, sizeof record, &velocity) ||
               decode(record, 9, &velocity);
    }
    if (argc != 3)
        return 2;
    char* end;
    unsigned long port = strtoul(argv[1], &end, 10);
    if (*end || !port || port > UINT16_MAX)
        return 2;
    unsigned long boot = strtoul(argv[2], &end, 10);
    if (*end || end == argv[2] || boot > UINT16_MAX)
        return 2;
    uint8_t wire[11];
    size_t count = fread(wire, 1, sizeof wire, stdin);
    if (ferror(stdin) || !decode(wire, count, &velocity))
        return 2;
    robot_sample sample = {ROBOT_CHASSIS, 0, (uint16_t)boot, velocity.sequence,
                           (uint16_t)velocity.linear};
    printf("velocity sequence=%" PRIu32 " linear=%d angular=%d\n",
           velocity.sequence, velocity.linear, velocity.angular);
    return robot_submit((uint16_t)port, sample);
}
