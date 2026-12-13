#ifndef DRIVE_H
#define DRIVE_H
#include "xplat_fsm.h"
#include "xplat_link.h"
#include "xplat_velocity.h"
#include <stdbool.h>

/** \file drive.h
 * One serialized owner per controller. Tick and sequence arithmetic use
 * unsigned milliseconds and modulo-2^32 serial order respectively.
 */
enum { POWER = 1, CHASSIS, LEFT, RIGHT, NODE_COUNT = 4 };
enum { CONNECT = 1, ARM, DRIVE, STOP, REPORT, STOPPED };
enum { OFFLINE, READY, ARMED, RUNNING, TRIPPED };
enum { LEASE_MS = 600, BODY_SIZE = 20, WIRE_SIZE = 2 * (BODY_SIZE + 3) + 2 };
typedef struct {
    uint8_t node, type;
    uint16_t session;
    uint32_t ticket;
    xplat_velocity_t velocity;
} drive_message;
typedef struct {
    xplat_fsm fsm;
    uint32_t ticket, last, sequence, rejected, timeouts;
    uint16_t session, demand;
    uint8_t node;
} controller;

/** \brief Frame a borrowed message into WIRE_SIZE bytes. Return actual count.
 */
size_t drive_encode(const drive_message* message, uint8_t* wire);
/** \brief Validate a complete Link-v1 payload. Preserve output on failure. */
bool drive_decode(const uint8_t* data, size_t size, drive_message* result);
/** \brief Match one pending transaction. A REPORT alone never proves STOP. */
bool drive_matches(const drive_message* command, const drive_message* report);
/** \brief Initialize disabled. The initial ticket belongs to the current boot.
 */
bool controller_start(controller* state, uint8_t node, uint32_t initial_ticket);
/** \brief Apply an addressed command after running expiry. An accepted
 * command advances the ticket. An addressed STOP always inhibits motion,
 * even if it cannot be acknowledged due to missing or stale identity.
 */
bool controller_accept(controller* state, const drive_message* message,
                       uint32_t now);
/** \brief Call before every use of demand. A local fault remains latched. */
void controller_tick(controller* state, uint32_t now, bool fault);
/** \brief Snapshot for the addressed peer. current is the raw sensor reading.
 */
drive_message controller_status(const controller* state, uint16_t current);
/** \brief Answer an accepted command after applying its output.
 * STOPPED requires a successful local disable, not just a state transition.
 */
drive_message controller_reply(const controller* state, uint16_t current,
                               bool stop_applied);
#endif
