/** \file Consumer boundary tests for the caller-owned octet FIFO. */
#include "xplat_ringbuffer.h"
#include <stdio.h>

#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            fprintf(stderr, "line %d: %s\n", __LINE__, #expr);                 \
            return 1;                                                          \
        }                                                                      \
    } while (0)

int main(void) {
    xplat_ringbuffer first = {0}, second = {0};
    uint8_t a[] = {0xc1, 0, 0, 0, 0xc2};
    uint8_t b[1];
    uint8_t out = 42;
    unsigned round;
    CHECK(!xplat_ringbuffer_init(NULL, b, 1));
    CHECK(!xplat_ringbuffer_init(&first, NULL, 3));
    CHECK(!xplat_ringbuffer_init(&first, b, 0));
    CHECK(!xplat_ringbuffer_push(NULL, 1));
    CHECK(!xplat_ringbuffer_pop(NULL, &out));
    CHECK(xplat_ringbuffer_init(&first, a + 1, 3));
    CHECK(xplat_ringbuffer_init(&second, b, 1));
    CHECK(!xplat_ringbuffer_pop(&first, &out) && out == 42);
    CHECK(xplat_ringbuffer_push(&second, 0xa5));
    CHECK(!xplat_ringbuffer_push(&second, 0));
    for (round = 0; round < 257; ++round) {
        CHECK(xplat_ringbuffer_push(&first, 1));
        CHECK(xplat_ringbuffer_push(&first, 2));
        CHECK(xplat_ringbuffer_push(&first, 3));
        CHECK(!xplat_ringbuffer_push(&first, 4));
        CHECK(!xplat_ringbuffer_pop(&first, NULL));
        CHECK(xplat_ringbuffer_pop(&first, &out) && out == 1);
        CHECK(xplat_ringbuffer_push(&first, 4));
        CHECK(xplat_ringbuffer_pop(&first, &out) && out == 2);
        CHECK(xplat_ringbuffer_pop(&first, &out) && out == 3);
        CHECK(xplat_ringbuffer_pop(&first, &out) && out == 4);
        CHECK(!xplat_ringbuffer_pop(&first, &out) && out == 4);
    }
    CHECK(!xplat_ringbuffer_init(&second, b, 0));
    CHECK(xplat_ringbuffer_pop(&second, &out) && out == 0xa5);
    CHECK(xplat_ringbuffer_push(&second, 9));
    CHECK(xplat_ringbuffer_init(&second, b, 1));
    CHECK(!xplat_ringbuffer_pop(&second, &out));
    CHECK(a[0] == 0xc1 && a[4] == 0xc2);
    printf(
        "PASS ringbuffer boundaries, wrap and isolation; context %zu C bytes\n",
        sizeof first);
    return 0;
}
