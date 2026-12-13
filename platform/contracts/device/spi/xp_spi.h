#ifndef XPLAT_XP_SPI_H
#define XPLAT_XP_SPI_H
#include <stdint.h>
/** \file xp_spi.h
 * \brief Single-owner SPI controller. Use from a main loop or one task
 * with the millisecond tick running. Never call from an ISR.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Open mode 0, MSB first, eight bits, 1 MHz. The caller owns
 * chip select. Returns 0 or -1 for reentry, invalid context or setup
 * failure. Failed setup releases the acquired pins.
 */
int xp_spi_open(void);
/** \brief Synchronously exchange 1..65535 bytes within 1..32767 ms.
 * Buffers must be disjoint and valid for this call. On failure, a prefix
 * may have transferred. Returns 0, -2 for timeout or -1 on other errors.
 */
int xp_spi_transfer(const uint8_t* tx, uint8_t* rx, uint16_t bytes,
                    uint16_t timeout_ms);
/** \brief Release the controller. Return 0 or -1 if closed or deinit failed. */
int xp_spi_close(void);
#ifdef __cplusplus
}
#endif
#endif
