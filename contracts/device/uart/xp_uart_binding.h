#ifndef XP_UART_BINDING_H
#define XP_UART_BINDING_H

#include <stdint.h>

/** \brief Static, immutable UART instance selected by a product's board route.
 * Selectors belong to the provider. Frequencies are in Hz, baudrate in bit/s.
 * The generated binding currently describes an 8-data-bit, one-stop-bit UART
 * with no parity, using nearest integral clock divisor within the board limit.
 */
typedef struct {
    uint_least16_t selector;
    uint_least16_t tx_pin;
    uint_least16_t rx_pin;
    uint_least16_t function;
    uint_least32_t clock_hz;
    uint_least32_t baudrate;
    uint_least16_t divisor;
} xp_uart_binding;

/** \brief Initialize one statically owned instance before traffic starts.
 * \param device Borrowed resolver-validated route with the declared clock
 * already active. The peripheral operator exclusively owns pins and clock
 * enables while initializing this instance.
 * \return 1 if configured, 0 for an unsupported or invalid binding.
 * Call once from startup or task context with exclusive access to hardware.
 * A rejected binding leaves the peripherals unchanged.
 */
int xp_uart_configure(const xp_uart_binding* device);

/** \brief Submit a single octet to an initialized UART when TX is ready.
 * \param device Borrowed configured instance with an exclusive TX owner.
 * \param byte Octet copied by value. No buffer survives the call.
 * \return 1 if accepted, 0 if busy or invalid. Nonblocking, valid in task or
 * ISR context with the caller serializing access to the same TX register.
 * Acceptance is not a wire-completion notification.
 */
int xp_uart_try_write(const xp_uart_binding* device, uint8_t byte);

#endif
