#ifndef XPLAT_XP_CAN_H
#define XPLAT_XP_CAN_H
#include <stdint.h>
/** \file xp_can.h
 * \brief Single-owner CAN data frames from a task or foreground main.
 * No ISR calls, remote frames or automatic retry. The caller owns every
 * buffer, which need only remain valid for the synchronous call.
 */
#ifdef __cplusplus
extern "C" {
#endif
/** \brief Select physical pins or a controller-internal loopback. */
typedef enum { XP_CAN_NORMAL, XP_CAN_LOOPBACK } xp_can_mode;
/** \brief Frame options. Bit rate switching requires FD. */
enum { XP_CAN_EXTENDED = 1, XP_CAN_FD = 2, XP_CAN_BRS = 4 };
/** \brief Unshifted 11-bit or 29-bit identifier and exact payload length. */
typedef struct {
    uint32_t id;
    uint8_t flags, length, data[64];
} xp_can_frame;
/** \brief Convert a four-bit DLC to bytes, or -1 if out of range. */
static inline int xp_can_length(unsigned dlc) {
    static const uint8_t sizes[] = {0, 1,  2,  3,  4,  5,  6,  7,
                                    8, 12, 16, 20, 24, 32, 48, 64};
    return dlc < 16 ? sizes[dlc] : -1;
}
/** \brief Return the exact DLC or -1 for an invalid identifier, length
 * or flag combination. No implicit padding to the next legal FD length.
 */
static inline int xp_can_dlc(const xp_can_frame* frame) {
    if (!frame || frame->flags > 7 ||
        frame->id > ((frame->flags & XP_CAN_EXTENDED) ? 0x1fffffffu : 0x7ffu) ||
        (!(frame->flags & XP_CAN_FD) &&
         ((frame->flags & XP_CAN_BRS) || frame->length > 8)))
        return -1;
    for (unsigned n = 0; n < 16; ++n)
        if (xp_can_length(n) == frame->length)
            return (int)n;
    return -1;
}
/** \brief Configure 500 kbit/s nominal and, on an FD controller, 1 Mbit/s
 * data with BRS. Requires an active tick. Return 0 or -1 on setup failure.
 * A failed open releases acquired resources and can be retried.
 */
int xp_can_open(xp_can_mode mode);
/** \brief Return 1 if queued (no delivery guarantee), 0 if busy or -1
 * on invalid state, unsupported frame, bus-off or controller error.
 */
int xp_can_send(const xp_can_frame* frame);
/** \brief Return 1 for a new frame, 0 when empty, -2 for FIFO overrun
 * or -1 for invalid state, argument, bus-off or protocol error. Only 1
 * modifies the output. Close and reopen after bus-off.
 */
int xp_can_take(xp_can_frame* out);
/** \brief Discard pending frames and reset. Requires an active tick.
 * Return 0 on success or -1 on invalid context, state or HAL failure.
 */
int xp_can_close(void);
#ifdef __cplusplus
}
#endif
#endif
