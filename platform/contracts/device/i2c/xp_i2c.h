#ifndef XPLAT_XP_I2C_H
#define XPLAT_XP_I2C_H
#include <stdint.h>
/** \file xp_i2c.h
 * \brief Single-controller, single-owner I2C standard mode.
 * Use from one task or main with a running millisecond clock. Never from
 * an ISR. A transaction uses one seven-bit address 0x08..0x77 and one
 * direction with STOP, 1..65535 bytes and a 1..32767 ms HAL timeout.
 * Data buffers remain caller-owned and valid for the synchronous call.
 * A failed transaction may have moved a prefix. Return 0 on success,
 * -2 on timeout, -3 for NACK or -1 for other errors.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Initialize once. Failure unwinds acquired resources. */
int xp_i2c_open(void);
/** \brief Write a single message, leaving data unmodified. */
int xp_i2c_write(uint8_t address, const uint8_t* data, uint16_t bytes,
                 uint16_t timeout_ms);
/** \brief Read a single message. Discard the buffer after failure. */
int xp_i2c_read(uint8_t address, uint8_t* data, uint16_t bytes,
                uint16_t timeout_ms);
/** \brief Release the controller and pins. Closing twice fails. */
int xp_i2c_close(void);
#ifdef __cplusplus
}
#endif
#endif
