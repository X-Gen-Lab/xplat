#ifndef XPLAT_XP_POWER_H
#define XPLAT_XP_POWER_H
/** \file xp_power.h
 * \brief Bare-metal foreground light sleep with the regular tick running.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Wait for an interrupt. A pending interrupt may return immediately.
 * The caller must recheck work after each wakeup. No clock tree reconfiguration
 * or deep sleep. Returns 0 after WFI, -1 from an ISR, when already configured
 * for deep sleep or when the wakeup tick is unavailable.
 */
int xp_power_idle(void);
#ifdef __cplusplus
}
#endif
#endif
