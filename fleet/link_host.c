/** \file Linux test adapter for the public C encoder and streaming decoder.
 * Each Host node owns one receiver. Allocation belongs to the test process.
 * Input is a simulated wire stream. There are no device I/O calls here.
 */
#include "xplat_link.h"
#include <stdlib.h>
#include <string.h>

/* The remote firmware example accepts up to 16 octets at the application. */
enum { APP_CAPACITY = 16 };

typedef struct {
    xplat_link_rx parser;
    uint8_t data[APP_CAPACITY];
} fleet_receiver;

fleet_receiver* fleet_receiver_new(void) {
    fleet_receiver* rx = malloc(sizeof *rx);
    if (rx) {
        xplat_link_init(&rx->parser, rx->data, sizeof rx->data);
    }
    return rx;
}

void fleet_receiver_free(fleet_receiver* rx) {
    free(rx);
}

void fleet_receiver_reset(fleet_receiver* rx) {
    xplat_link_init(&rx->parser, rx->data, sizeof rx->data);
}

/* Return -1 for a rejected frame, zero for an incomplete frame, or one for a
 * checked frame. out is a caller-owned APP_CAPACITY buffer. */
int fleet_receiver_feed(fleet_receiver* rx, uint8_t byte, uint8_t* out,
                        size_t* length) {
    xplat_link_event event = xplat_link_feed(&rx->parser, byte, length);
    if (event == XPLAT_LINK_FRAME) {
        memcpy(out, rx->data, *length);
        return 1;
    }
    return event == XPLAT_LINK_MORE ? 0 : -1;
}
