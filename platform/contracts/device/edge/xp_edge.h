#ifndef XPLAT_XP_EDGE_H
#define XPLAT_XP_EDGE_H
#include <stdint.h>
/** \file xp_edge.h
 * \brief Observe falling-edge interrupts. Use from main or one task.
 * Operations are synchronous and nonblocking. Events while masked may
 * coalesce. No debounce, edge timestamps or physical pulse count guarantee.
 * Return 0 on success or -1 on invalid state, argument or ISR context.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Start with a zero counter. Reject a second open. */
int xp_edge_open(void);
/** \brief Copy and clear the saturating counter in a short critical section.
 * The caller owns out and keeps it valid only for this call.
 */
int xp_edge_take(uint32_t* out);
/** \brief Stop observing and discard any unread events. Requires open. */
int xp_edge_close(void);
#ifdef __cplusplus
}
#endif
#endif
