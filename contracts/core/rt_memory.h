#ifndef XPLAT_RT_MEMORY_H
#define XPLAT_RT_MEMORY_H
#include <stddef.h>

/** \file rt_memory.h
 * A borrowed span in ordinary writable data memory. Capacity counts C bytes.
 * The caller supplies suitably aligned storage for the operation and retains
 * ownership. Each consumer documents the lifetime, overlap and empty rules.
 * Program-memory and DMA references require their own target contracts.
 */
typedef struct {
    void* data;
    size_t capacity;
} rt_buffer;
#endif
