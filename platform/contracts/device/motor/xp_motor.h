#ifndef XPLAT_XP_MOTOR_H
#define XPLAT_XP_MOTOR_H
#include <stdint.h>

/** \file xp_motor.h
 * \brief One current-controlled complementary PWM pair per controller.
 *
 * A single task or main-loop owner serializes these calls, never an ISR.
 * Every operation is synchronous, borrows its arguments only during the
 * call and returns zero or -1. ADC and encoder counts are uncalibrated.
 * This API does not establish safe operating limits for a physical load.
 */
#ifdef __cplusplus
extern "C" {
#endif
enum {
    XP_MOTOR_BREAK = 1,
    XP_MOTOR_OVERCURRENT = 2,
    XP_MOTOR_TIMING = 4,
    XP_MOTOR_ADC = 8,
    XP_MOTOR_EXPIRED = 16,
    XP_MOTOR_DMA = 32
};

typedef struct {
    uint32_t cycle;   /**< Injected sample counter, modulo 2^32. */
    uint16_t current; /**< Latest 12-bit current sample. */
    uint16_t encoder; /**< Quadrature count, modulo 2^16. */
    uint16_t
        duty; /**< Requested compare value for the next PWM period, ticks. */
    unsigned fault; /**< Latched XP_MOTOR_* bit mask. */
} xp_motor_sample;

/** \brief Initialize once, sampling with outputs disabled.
 * Calibration has a bounded polling budget. Failed initialization releases
 * the acquired resources. Reopening an active controller is rejected.
 */
int xp_motor_open(void);
/** \brief Request current control or renew the same trip limit.
 * Demand and trip are ADC counts, 0 < demand < trip <= 4095. Lease is
 * 1..2000 PWM cycles. Requires four consecutive samples without break,
 * no pending fault and a current sample below trip. Invalid drive commands
 * disable an open output. No automatic restart after a fault.
 */
int xp_motor_drive(uint16_t demand, uint16_t trip, uint16_t lease);
/** \brief Disable immediately. Repeatable while open. Preserves faults. */
int xp_motor_stop(void);
/** \brief Take an interrupt-coherent snapshot. Requires an open controller. */
int xp_motor_read(xp_motor_sample* out);
/** \brief Read one regular ADC sample using a bounded DMA transfer.
 * Caller storage is updated only after successful transfer completion.
 * A DMA error or timeout latches a fault requiring close and reinitialization.
 */
int xp_motor_aux(uint16_t* out);
/** \brief Clear a latched, recoverable fault after fresh healthy samples.
 * Requires four consecutive valid periods with break released and current
 * strictly below the latched trip, including a trip on the first request.
 * Other requests cannot relax that limit. ADC/DMA faults require reopening.
 * Leaves outputs disabled. A separate drive is mandatory.
 */
int xp_motor_recover(void);
/** \brief Disable, stop sampling and release resources. Requires open. */
int xp_motor_close(void);
#ifdef __cplusplus
}
#endif
#endif
