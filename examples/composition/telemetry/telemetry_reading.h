#ifndef TELEMETRY_READING_H
#define TELEMETRY_READING_H

#include <stdint.h>

/** \file telemetry_reading.h
 * Example product wire format for unsigned sensor readings.
 */

/** \brief Checksum an unsigned sensor ID followed by its raw reading.
 * Each field occupies two little-endian wire octets. Input values are copied.
 * \return CRC-16/IBM-3740 over the four octets. All field values are valid.
 * Reentrant, bounded to four octets, nonblocking, callable from task or ISR.
 */
uint16_t telemetry_reading_crc(uint16_t sensor_id, uint16_t reading);

#endif
