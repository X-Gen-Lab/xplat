#include "rt_packet.h"
#include "xplat_link.h"

rt_packet_status rt_packet_encode(rt_packet_view packet, rt_buffer destination,
                                  size_t* written) {
    if (!written)
        return RT_PACKET_INVALID;
    *written = 0;
    if (packet.size > UINT8_MAX || (packet.size && !packet.data) ||
        (destination.capacity && !destination.data))
        return RT_PACKET_INVALID;
    *written = xplat_link_encode(packet.data, packet.size, destination.data,
                                 destination.capacity);
    return *written ? RT_PACKET_OK : RT_PACKET_FULL;
}
