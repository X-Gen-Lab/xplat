#ifndef XP_IDF_EMAC_H
#define XP_IDF_EMAC_H

#include "esp_err.h"

/** \file xp_idf_emac.h
 * One IP101GRI PHY on the P4 Function EV board. A single task owns the
 * generated device for the process lifetime. The IP stack and default event
 * loop belong to the caller and outlive the interface. No ISR entry points.
 */
typedef struct {
    int selector, rxdv, rxd0, rxd1, mdc, txd0, txd1, txen, clk, reset, mdio;
} xp_idf_emac;

/** \brief Start asynchronous DHCP. Returns 1 after successful driver start.
 * Observe IP_EVENT_ETH_GOT_IP separately before using the interface.
 */
int xp_idf_emac_init(const xp_idf_emac* device);
/** \brief Return the most recent start result, including a rollback failure. */
esp_err_t xp_idf_emac_error(void);
/** \brief Stop and release in dependency order. Safe before start and after
 * successful stop. On release failure, do not reuse the remaining resources.
 */
esp_err_t xp_idf_emac_stop(void);

#endif
