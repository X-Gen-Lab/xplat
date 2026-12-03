#ifndef XPLAT_RINGBUFFER_H
#define XPLAT_RINGBUFFER_H

#include <stddef.h>
#include <stdint.h>

/**
 * \file xplat_ringbuffer.h
 * \brief Bounded octet FIFO with caller-owned storage.
 * \details Requires uint8_t. Each instance and its backing array must be
 * distinct, writable objects. The caller serializes every access to a shared
 * instance, including interrupt access. Calls take constant time and perform
 * no allocation, waiting, callbacks or port I/O.
 */

/** \brief Per-instance cursor and borrowed storage; fields are private. */
typedef struct {
    uint8_t* storage;
    size_t capacity;
    size_t head;
    size_t count;
} xplat_ringbuffer;

/**
 * \brief Initialize an empty FIFO, or reset an existing one to empty.
 * \param fifo Writable instance to configure.
 * \param storage Borrowed array of at least capacity octets, valid until reset
 * or last use. Its initial contents need no initialization.
 * \param capacity Positive size of the array. All slots can hold data.
 * \return 1 on success, 0 for a null argument or zero capacity. A failed
 * initialization leaves the previous instance unchanged.
 */
static inline int xplat_ringbuffer_init(xplat_ringbuffer* fifo,
                                        uint8_t* storage, size_t capacity) {
    if (fifo == NULL || storage == NULL || capacity == 0) {
        return 0;
    }
    fifo->storage = storage;
    fifo->capacity = capacity;
    fifo->head = 0;
    fifo->count = 0;
    return 1;
}

/**
 * \brief Append one octet to an initialized FIFO.
 * \return 1 on success, 0 for a null or full FIFO. A failed push preserves
 * queued data and cursors.
 */
static inline int xplat_ringbuffer_push(xplat_ringbuffer* fifo, uint8_t octet) {
    size_t until_end;
    size_t tail;
    if (fifo == NULL || fifo->count == fifo->capacity) {
        return 0;
    }
    /* Compute (head + count) modulo capacity without overflowing size_t. */
    until_end = fifo->capacity - fifo->head;
    if (fifo->count < until_end) {
        tail = fifo->head + fifo->count;
    } else {
        tail = fifo->count - until_end;
    }
    fifo->storage[tail] = octet;
    ++fifo->count;
    return 1;
}

/**
 * \brief Remove the oldest octet from an initialized FIFO.
 * \param fifo Caller-owned FIFO.
 * \param out Writable result outside the FIFO and its backing array.
 * \return 1 on success, 0 for a null argument or empty FIFO. A failed pop
 * preserves the result, queued data and cursors.
 */
static inline int xplat_ringbuffer_pop(xplat_ringbuffer* fifo, uint8_t* out) {
    if (fifo == NULL || out == NULL || fifo->count == 0) {
        return 0;
    }
    *out = fifo->storage[fifo->head];
    ++fifo->head;
    if (fifo->head == fifo->capacity) {
        fifo->head = 0;
    }
    --fifo->count;
    return 1;
}

#endif
