#ifndef XP_IDF_NETWORK_H
#define XP_IDF_NETWORK_H

#include "esp_err.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/** \file xp_idf_network.h
 * One owner task controls the process-wide station and MQTT service. Initialize
 * NVS, esp_netif and the default event loop first. Wi-Fi uses the station
 * profile provisioned by IDF. In external mode the caller owns the IP link
 * (for example Ethernet) through shutdown. No operations from ISR context.
 */
typedef struct {
    bool ip, broker;
    int last_error;
    uint32_t connections, failures, dropped;
} xp_idf_network_status;

/** \brief Start an asynchronous MQTT-over-TLS session. Keep the validated
 * DNS or dotted IPv4 address and caller-owned network alive through stop.
 * Startup and stop may block on SDK lifecycle calls. Retry stop after a release
 * error.
 */
esp_err_t xp_idf_network_start(const char* host, uint16_t port, bool station);
/** \brief Service link events from the owner at least every 100 ms.
 * External mode observes the caller's default IPv4 netif separately from
 * MQTT. Keep that interface alive during calls. A new session resets counts.
 */
xp_idf_network_status xp_idf_network_step(uint32_t now);
/** \brief Enqueue a borrowed binary record, copied before return. QoS 1
 * enqueue does not imply acknowledgement. Report offline and backpressure.
 */
esp_err_t xp_idf_network_publish(const uint8_t* data, size_t size);
/** \brief Send one bounded IPv4 datagram. No delivery acknowledgement. */
esp_err_t xp_idf_network_datagram(const char* address, uint16_t port,
                                  const uint8_t* data, size_t size);
/** \brief Stop transport before releasing Wi-Fi, leaving shared services up. */
esp_err_t xp_idf_network_stop(void);

#endif
