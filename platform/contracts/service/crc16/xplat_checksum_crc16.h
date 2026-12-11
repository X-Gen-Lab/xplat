#ifndef XPLAT_CHECKSUM_CRC16_H
#define XPLAT_CHECKSUM_CRC16_H

#include <stddef.h>
#include <stdint.h>

/** \file xplat_checksum_crc16.h
 * checksum.crc16 v1 uses CRC-16/IBM-3740 on targets with 8-bit octets.
 * Width 16, polynomial 0x1021, init 0xffff, refin and refout false,
 * xorout 0. ASCII "123456789" yields 0x29b1.
 */
#define XPLAT_CHECKSUM_CRC16_INIT 0xffffu

/** \brief Fold a borrowed span of wire octets into a caller-owned register.
 * \param state Writable 16-bit register exclusively owned for this call.
 * Initialize to XPLAT_CHECKSUM_CRC16_INIT for a new message. After the last
 * update its value is the final checksum. Separate registers are independent.
 * \param octets Readable input valid for the duration of the call. May be
 * NULL when count is zero. The provider retains no pointer.
 * \param count Number of wire octets. Empty input preserves the register.
 * \return 1 on success. A null state or a null nonempty input returns 0 and
 * leaves any supplied register unchanged.
 *
 * Synchronous, nonblocking and reentrant on separate registers. No allocation
 * or I/O. Task and ISR callers budget time proportional to count.
 */
int xplat_checksum_crc16_update(uint16_t* state, const uint8_t* octets,
                                size_t count);

#endif
