#ifndef XPLAT_XP_SERIAL_H
#define XPLAT_XP_SERIAL_H
#include <stdint.h>

/** \file xp_serial.h
 * \brief One exclusive 8N1 line in a single task or main-loop context.
 * Interrupts and the millisecond clock must remain enabled. Serialize
 * reads, writes, open and close at the caller. Buffers are borrowed only
 * during each operation. On transfer failure a prefix may have moved.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Open at 9600, 57600 or 115200 baud. Returns zero or -1 on
 * bad input, reentry or failed setup. A failed setup releases the pins.
 */
int xp_serial_open(uint32_t baud);
/** \brief Read one byte. Returns 1 on success, 0 if empty and -1 on
 * an invalid call or receive error. Only success changes the result.
 */
int xp_serial_try_read(uint8_t* octet);
/** \brief Submit one byte. Returns 1 when accepted, 0 when busy and -1
 * on an invalid call. Acceptance does not imply wire completion.
 */
int xp_serial_try_write(uint8_t octet);
/** \brief Send bytes and wait for line completion. Return zero or -1.
 * Nonempty buffer, total timeout 1..32767 ms. No automatic retry.
 */
int xp_serial_send(const uint8_t* data, uint16_t bytes, uint16_t timeout_ms);
/** \brief Receive exactly bytes within 1..32767 ms. Return zero or -1.
 * A failed read can modify a prefix and the caller must resynchronize.
 */
int xp_serial_receive(uint8_t* data, uint16_t bytes, uint16_t timeout_ms);
/** \brief Abort pending data and release the line. Return zero or -1
 * on a closed line, disallowed context or hardware deinit failure.
 */
int xp_serial_close(void);
#ifdef __cplusplus
}
#endif
#endif
