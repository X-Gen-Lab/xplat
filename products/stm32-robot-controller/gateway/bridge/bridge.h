#ifndef ROBOT_BRIDGE_H
#define ROBOT_BRIDGE_H
#include "drive.h"

/** \file bridge.h
 * Stop-and-wait Link-v1 router. One serialized owner, no heap or ISR calls.
 * A request may occupy the bus for less than half the controller lease.
 */
enum { LINUX_SIDE, MCU_SIDE, BRIDGE_TIMEOUT_MS = 250 };
typedef struct {
    xplat_link_rx rx;
    uint8_t body[BODY_SIZE];
    uint32_t last;
} bridge_input;
typedef struct {
    bridge_input input[2];
    drive_message request;
    uint32_t started, timeouts, rejected;
    bool waiting;
} robot_bridge;
/** Output owned by the caller until drained. Never feed while output is
 * pending. */
typedef struct {
    uint8_t destination, wire[WIRE_SIZE];
    size_t count;
} bridge_output;
/** Initialize both decoders in their final storage. */
bool bridge_open(robot_bridge* bridge);
/** Invalidate a request whose report never arrived. */
bool bridge_expire(robot_bridge* bridge, uint32_t now);
/** Consume one wire byte and return true only for a complete output frame. */
bool bridge_feed(robot_bridge* bridge, unsigned source, uint8_t byte,
                 uint32_t now, bridge_output* out);
#endif
