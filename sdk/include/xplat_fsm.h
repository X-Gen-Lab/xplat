#ifndef XPLAT_FSM_H
#define XPLAT_FSM_H

#include <stddef.h>
#include <stdint.h>

/**
 * \file xplat_fsm.h
 * \brief Deterministic state machine with an immutable, caller-owned table.
 * \details Each instance borrows a row-major octet table in ordinary
 * data-addressable storage. Instances may share a table; the caller serializes
 * all accesses to an individual instance, including interrupt access. All calls
 * run synchronously without allocation, callbacks, waiting or port I/O.
 */

/** \brief Table entry denoting an event with no transition. */
#define XPLAT_FSM_NO_TRANSITION UINT8_MAX

/** \brief Per-instance machine; state is readable, all fields are
 * library-managed. */
typedef struct {
    const uint8_t* table;
    uint8_t state;
    uint8_t event_count;
} xplat_fsm;

/**
 * \brief Validate the complete table and set the initial state.
 * \param fsm Writable instance.
 * \param table Immutable array, indexed as state * event_count + event.
 * Entries are state IDs or XPLAT_FSM_NO_TRANSITION. Keep it valid until
 * reinitialization or last use.
 * \param length Exact array length in octets.
 * \param state_count Number of states, 1..255; IDs start at zero.
 * \param event_count Number of events, 1..255; IDs start at zero.
 * \param initial Initial state ID, strictly below state_count.
 * \return 1 on success, 0 for null arguments, invalid dimensions, initial
 * state or entry. On failure the old instance remains usable.
 * \note Initialization scans at most length entries (maximum 65,025).
 */
static inline int xplat_fsm_init(xplat_fsm* fsm, const uint8_t* table,
                                 size_t length, uint8_t state_count,
                                 uint8_t event_count, uint8_t initial) {
    size_t i;
    if (fsm == NULL || table == NULL || event_count == 0 ||
        initial >= state_count || length != (size_t)state_count * event_count) {
        return 0;
    }
    for (i = 0; i < length; ++i) {
        if (table[i] >= state_count && table[i] != XPLAT_FSM_NO_TRANSITION) {
            return 0;
        }
    }
    fsm->table = table;
    fsm->state = initial;
    fsm->event_count = event_count;
    return 1;
}

/**
 * \brief Apply one event to an initialized machine in constant time.
 * \return 1 for a defined transition, including an explicit self-transition.
 * Returns 0 for a null instance, out-of-range event or absent transition;
 * the current state remains unchanged.
 */
static inline int xplat_fsm_step(xplat_fsm* fsm, uint8_t event) {
    uint8_t next;
    if (fsm == NULL || event >= fsm->event_count) {
        return 0;
    }
    next = fsm->table[(size_t)fsm->state * fsm->event_count + event];
    if (next == XPLAT_FSM_NO_TRANSITION) {
        return 0;
    }
    fsm->state = next;
    return 1;
}

#endif
