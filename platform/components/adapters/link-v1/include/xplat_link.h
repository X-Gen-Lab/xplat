#ifndef XPLAT_LINK_H
#define XPLAT_LINK_H

#include <limits.h>
#include <stddef.h>
#include <stdint.h>

#if CHAR_BIT != 8 || !defined(UINT8_MAX) || !defined(UINT16_MAX)
#error                                                                         \
    "This link provider requires 8-bit C bytes and exact uint8_t and uint16_t."
#endif

typedef enum {
    XPLAT_LINK_MORE,
    XPLAT_LINK_FRAME,
    XPLAT_LINK_BAD_FRAME,
    XPLAT_LINK_OVERSIZE
} xplat_link_event;

/* Caller retains this state and payload buffer for the life of one receiver. */
typedef struct {
    uint8_t* buffer;
    uint16_t crc;
    uint8_t capacity;
    uint8_t expected;
    uint8_t used;
    uint8_t state;
    uint8_t escaped;
} xplat_link_rx;

/* capacity is in [0,255]. A null buffer is valid only for zero capacity. */
int xplat_link_init(xplat_link_rx* rx, uint8_t* buffer, size_t capacity);

/* rx must be initialized. On FRAME, the buffer contains *frame_length octets.
 * frame_length may be null. Consume the view before passing more input.
 * Serialize all calls on one receiver. */
xplat_link_event xplat_link_feed(xplat_link_rx* rx, uint8_t octet,
                                 size_t* frame_length);

/* Input and output must not overlap. On failure returns 0 and leaves out
 * untouched. Worst-case capacity for n payload octets is 2*(n+3)+2. */
size_t xplat_link_encode(const uint8_t* payload, size_t length, uint8_t* out,
                         size_t capacity);

#endif
