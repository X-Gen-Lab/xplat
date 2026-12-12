#include "xplat_link.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef CHECK
#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            fprintf(stderr, "contract failure at line %d: %s\n", __LINE__,     \
                    #expr);                                                    \
            exit(EXIT_FAILURE);                                                \
        }                                                                      \
    } while (0)
#endif

/* Independently calculated wire vectors. */
static const uint8_t empty[] = {0x7e, 0x00, 0xe1, 0xf0, 0x7e};
static const uint8_t stuffed[] = {0x7e, 0x02, 0x7d, 0x5d, 0x7d,
                                  0x5e, 0x43, 0xa0, 0x7e};
static const uint8_t abc[] = {0x7e, 0x03, 0x61, 0x62, 0x63, 0x82, 0xca, 0x7e};

typedef struct {
    size_t frames;
    size_t bad;
    size_t oversize;
    size_t latest_length;
} observations;

static void deliver(xplat_link_rx* rx, observations* events,
                    const uint8_t* input, size_t count) {
    size_t i;
    for (i = 0; i < count; ++i) {
        switch (xplat_link_feed(rx, input[i], &events->latest_length)) {
            case XPLAT_LINK_FRAME:
                ++events->frames;
                break;
            case XPLAT_LINK_BAD_FRAME:
                ++events->bad;
                break;
            case XPLAT_LINK_OVERSIZE:
                ++events->oversize;
                break;
            case XPLAT_LINK_MORE:
                break;
        }
    }
}

static void golden_vectors(void) {
    uint8_t output[16];
    uint8_t receive[3];
    const uint8_t reserved[] = {0x7d, 0x7e};
    size_t split;
    xplat_link_rx rx;
    observations events = {0};
    CHECK(xplat_link_encode(NULL, 0, output, sizeof output) == sizeof empty);
    CHECK(memcmp(output, empty, sizeof empty) == 0);
    CHECK(xplat_link_init(&rx, NULL, 0));
    deliver(&rx, &events, empty, sizeof empty);
    CHECK(events.frames == 1 && events.latest_length == 0);
    CHECK(xplat_link_encode(reserved, 2, output, sizeof output) ==
          sizeof stuffed);
    CHECK(memcmp(output, stuffed, sizeof stuffed) == 0);
    for (split = 0; split <= sizeof stuffed; ++split) {
        observations parts = {0};
        CHECK(xplat_link_init(&rx, receive, sizeof receive));
        deliver(&rx, &parts, stuffed, split);
        deliver(&rx, &parts, stuffed + split, sizeof stuffed - split);
        CHECK(parts.frames == 1 && parts.bad == 0 && parts.oversize == 0);
        CHECK(parts.latest_length == 2 && memcmp(receive, reserved, 2) == 0);
    }
}

static void corruption_and_resync(void) {
    static const uint8_t noise[] = {0xbe, 0xef, 0x01};
    static const uint8_t cut[] = {0x7e, 0x03, 0x61};
    static const uint8_t invalid_escape[] = {0x7e, 0x7d, 0x00, 0x61};
    static const uint8_t dangling_escape[] = {0x7e, 0x7d};
    static const uint8_t overrun[] = {0x7e, 0x00, 0xe1, 0xf0, 0x09};
    static const uint8_t oversize[] = {0x7e, 0x04, 0x05, 0x88};
    uint8_t corrupt[sizeof abc];
    uint8_t guarded[5] = {0x11, 0, 0, 0, 0x22};
    xplat_link_rx rx;
    observations events = {0};
    CHECK(xplat_link_init(&rx, guarded + 1, 3));
    memcpy(corrupt, abc, sizeof abc);
    corrupt[3] ^= 1;
    deliver(&rx, &events, noise, sizeof noise);
    deliver(&rx, &events, corrupt, sizeof corrupt);
    deliver(&rx, &events, cut, sizeof cut);
    deliver(&rx, &events, invalid_escape, sizeof invalid_escape);
    deliver(&rx, &events, dangling_escape, sizeof dangling_escape);
    deliver(&rx, &events, overrun, sizeof overrun);
    deliver(&rx, &events, oversize, sizeof oversize);
    deliver(&rx, &events, abc, sizeof abc);
    /* The closing flag can also open the next frame. */
    deliver(&rx, &events, abc + 1, sizeof abc - 1);
    CHECK(events.bad == 5 && events.oversize == 1 && events.frames == 2);
    CHECK(events.latest_length == 3 && memcmp(guarded + 1, "abc", 3) == 0);
    CHECK(guarded[0] == 0x11 && guarded[4] == 0x22);
}

static void all_lengths(void) {
    uint8_t payload[255], wire[518], received[255];
    size_t length, i, used;
    for (i = 0; i < sizeof payload; ++i) {
        payload[i] = (uint8_t)(i + 1);
    }
    for (length = 0; length <= sizeof payload; ++length) {
        xplat_link_rx rx;
        observations events = {0};
        CHECK(xplat_link_init(&rx, received, length));
        used = xplat_link_encode(payload, length, wire, sizeof wire);
        CHECK(used > 0 && used <= 2 * (length + 3) + 2);
        deliver(&rx, &events, wire, used);
        CHECK(events.latest_length == length && events.frames == 1);
        CHECK(events.bad == 0 && events.oversize == 0);
        CHECK(memcmp(payload, received, length) == 0);
    }
}

static void independent_instances(void) {
    xplat_link_rx first, second;
    uint8_t a[3], b[2];
    observations ea = {0}, eb = {0};
    size_t i;
    CHECK(xplat_link_init(&first, a, sizeof a));
    CHECK(xplat_link_init(&second, b, sizeof b));
    for (i = 0; i < sizeof stuffed; ++i) {
        if (i < sizeof abc) {
            deliver(&first, &ea, abc + i, 1);
        }
        deliver(&second, &eb, stuffed + i, 1);
    }
    CHECK(ea.frames == 1 && ea.latest_length == 3 && memcmp(a, "abc", 3) == 0);
    CHECK(eb.frames == 1 && eb.latest_length == 2 && b[0] == 0x7d &&
          b[1] == 0x7e);
}

static void api_boundaries(void) {
    xplat_link_rx rx;
    size_t i;
    uint8_t wire[8], payload[] = {'a', 'b', 'c'};
    CHECK(!xplat_link_init(NULL, NULL, 0));
    CHECK(!xplat_link_init(&rx, NULL, 1));
    CHECK(!xplat_link_init(&rx, wire, 256));
    memset(wire, 0xa5, sizeof wire);
    CHECK(xplat_link_encode(NULL, 3, wire, sizeof wire) == 0);
    CHECK(xplat_link_encode(payload, 256, wire, sizeof wire) == 0);
    CHECK(xplat_link_encode(payload, 3, NULL, sizeof wire) == 0);
    CHECK(xplat_link_encode(payload, 3, wire, sizeof wire - 1) == 0);
    for (i = 0; i < sizeof wire; ++i) {
        CHECK(wire[i] == 0xa5);
    }
    CHECK(xplat_link_encode(payload, 3, wire, sizeof wire) == sizeof abc);
    CHECK(memcmp(wire, abc, sizeof abc) == 0);
}

int main(void) {
    golden_vectors();
    corruption_and_resync();
    all_lengths();
    independent_instances();
    api_boundaries();
    printf("PASS link contracts: wire vectors, split points, CRC, resync, "
           "bounds, 256 lengths, instance isolation (context=%zu C bytes)\n",
           sizeof(xplat_link_rx));
    return EXIT_SUCCESS;
}
