#ifndef XPLAT_RT_PACKET_H
#define XPLAT_RT_PACKET_H
#include "rt_memory.h"
#include <stdint.h>

/** \file rt_packet.h
 * A borrowed packet with a length in wire octets. A null data pointer is
 * permitted for an empty packet. The caller retains storage until return.
 */
typedef struct {
    const uint8_t* data;
    size_t size;
} rt_packet_view;

typedef enum {
    RT_PACKET_OK,
    RT_PACKET_INVALID,
    RT_PACKET_FULL
} rt_packet_status;

/** \brief Encode one whole packet using the bound wire contract.
 * The caller provides disjoint source and destination storage and a separate
 * count. On success written gives the encoded size. On failure the destination
 * is untouched and a supplied count is set to zero. No allocation or I/O.
 * Synchronous and reentrant. A provider may impose a maximum payload.
 */
rt_packet_status rt_packet_encode(rt_packet_view packet, rt_buffer destination,
                                  size_t* written);
#endif
