#include "xp_transfer.h"
#include "rt_stream.h"
#include "rt_time.h"

static int active(xp_transfer_result_t state) {
    return state == XP_TRANSFER_READY || state == XP_TRANSFER_WAIT;
}

static xp_transfer_result_t finish(xp_transfer_t* transfer,
                                   xp_transfer_result_t result) {
    transfer->buffer.destination = NULL;
    transfer->state = result;
    return result;
}

static xp_transfer_result_t begin(xp_transfer_t* transfer, size_t size,
                                  uint32_t start, uint32_t timeout) {
    if (!transfer)
        return XP_TRANSFER_INVALID;
    if (active(transfer->state))
        return XP_TRANSFER_BUSY;
    transfer->size = size;
    transfer->count = 0;
    transfer->start_ms = start;
    transfer->timeout_ms = timeout;
    return finish(transfer, size == 0 ? XP_TRANSFER_DONE : XP_TRANSFER_READY);
}

xp_transfer_result_t xp_transfer_read(xp_transfer_t* transfer,
                                      uint8_t* destination, size_t size,
                                      uint32_t start_ms, uint32_t timeout_ms) {
    xp_transfer_result_t result;
    if (!destination && size)
        return XP_TRANSFER_INVALID;
    result = begin(transfer, size, start_ms, timeout_ms);
    if (result == XP_TRANSFER_READY) {
        transfer->writing = 0;
        transfer->buffer.destination = destination;
    }
    return result;
}

xp_transfer_result_t xp_transfer_write(xp_transfer_t* transfer,
                                       const uint8_t* source, size_t size,
                                       uint32_t start_ms, uint32_t timeout_ms) {
    xp_transfer_result_t result;
    if (!source && size)
        return XP_TRANSFER_INVALID;
    result = begin(transfer, size, start_ms, timeout_ms);
    if (result == XP_TRANSFER_READY) {
        transfer->writing = 1;
        transfer->buffer.source = source;
    }
    return result;
}

xp_transfer_result_t xp_transfer_step(xp_transfer_t* transfer, rt_port* port,
                                      uint32_t now_ms, size_t budget) {
    if (!transfer)
        return XP_TRANSFER_INVALID;
    if (!active(transfer->state))
        return transfer->state;
    if (!port)
        return XP_TRANSFER_INVALID;
    if (rt_elapsed(now_ms, transfer->start_ms, transfer->timeout_ms))
        return finish(transfer, XP_TRANSFER_TIMEOUT);
    while (budget > 0) {
        rt_io status;
        --budget;
        if (transfer->writing) {
            status = rt_write(port, transfer->buffer.source[transfer->count]);
        } else {
            uint8_t octet;
            status = rt_read(port, &octet);
            if (status == RT_OK)
                transfer->buffer.destination[transfer->count] = octet;
        }
        switch (status) {
            case RT_OK:
                ++transfer->count;
                if (transfer->count == transfer->size)
                    return finish(transfer, XP_TRANSFER_DONE);
                transfer->state = XP_TRANSFER_READY;
                break;
            case RT_WAIT:
                transfer->state = XP_TRANSFER_WAIT;
                return transfer->state;
            case RT_LOST:
                return finish(transfer, XP_TRANSFER_LOST);
            case RT_END:
                return finish(transfer, XP_TRANSFER_END);
            default:
                return finish(transfer, XP_TRANSFER_FAULT);
        }
    }
    return transfer->state;
}

xp_transfer_result_t xp_transfer_cancel(xp_transfer_t* transfer) {
    if (!transfer)
        return XP_TRANSFER_INVALID;
    return active(transfer->state) ? finish(transfer, XP_TRANSFER_CANCELLED)
                                   : transfer->state;
}
