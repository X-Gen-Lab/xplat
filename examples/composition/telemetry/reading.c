#include "telemetry_reading.h"
#include "xplat_checksum_crc16.h"

uint16_t telemetry_reading_crc(uint16_t sensor_id, uint16_t reading) {
    const uint8_t record[] = {(uint8_t)sensor_id, (uint8_t)(sensor_id >> 8),
                              (uint8_t)reading, (uint8_t)(reading >> 8)};
    uint16_t crc = XPLAT_CHECKSUM_CRC16_INIT;
    (void)xplat_checksum_crc16_update(&crc, record, sizeof(record));
    return crc;
}
