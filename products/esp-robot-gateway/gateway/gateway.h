#ifndef ROBOT_GATEWAY_H
#define ROBOT_GATEWAY_H

#include "xplat_link.h"
#include <stdbool.h>

/** \file gateway.h
 * Each gateway has one task owner. Time wraps modulo 2^32 ms. Call expire at
 * least once per wrap. Pointers are borrowed only for each bounded call.
 */
enum {
    ROBOT_POWER = 1,
    ROBOT_CHASSIS = 2,
    ROBOT_SENSOR = 3,
    ROBOT_NODES = 3,
    ROBOT_FAULT = 1,
    ROBOT_UPDATE_FAILED = 2,
    ROBOT_PAYLOAD = 12,
    ROBOT_MAX_WIRE = 2 * (ROBOT_PAYLOAD + 3) + 2,
    ROBOT_CONFIG_SIZE = 8
};
typedef struct {
    uint8_t node, flags;
    uint16_t boot;
    uint32_t sequence;
    uint16_t value;
} robot_sample;
typedef struct {
    robot_sample sample;
    uint32_t seen_ms, restarts;
    bool online;
} robot_node;
typedef struct {
    uint16_t timeout_ms, collector_port;
} robot_config;
typedef struct {
    robot_node nodes[ROBOT_NODES];
    robot_config config;
    uint32_t accepted, invalid, stale, expired, failures;
} robot_gateway;
typedef enum { ROBOT_REJECT, ROBOT_PROBE, ROBOT_ACCEPT } robot_result;

/** \brief Encode or validate an exact versioned, checksummed record.
 * Return false on invalid fields or length. Failure preserves output.
 */
bool robot_config_write(robot_config config, uint8_t out[ROBOT_CONFIG_SIZE]);
bool robot_config_read(robot_config* config, const uint8_t* data, size_t size);
/** \brief Reset volatile sessions after validating the configuration. */
bool robot_gateway_init(robot_gateway* gateway, robot_config config);
/** \brief Validate a sample and emit its canonical, unframed payload.
 * Invalid samples leave the caller's output unchanged.
 */
bool robot_payload(robot_sample sample, uint8_t out[ROBOT_PAYLOAD]);
/** \brief Build a single Link-v1 frame or return zero for invalid input. */
size_t robot_frame(robot_sample sample, uint8_t* output, size_t capacity);
/** \brief Accept one CRC-checked payload. Serial numbers use half-range
 * ordering within one boot. A newer boot starts an independent sequence.
 */
robot_result robot_receive(robot_gateway* gateway, const uint8_t* data,
                           size_t size, uint32_t now);
/** \brief Return the bit mask of newly expired nodes. */
unsigned robot_expire(robot_gateway* gateway, uint32_t now);
/** \brief Exercise the shared wire and state path on startup, using private
 * state. No synthetic observation is retained in live product state.
 */
bool robot_self_check(void);
#endif
