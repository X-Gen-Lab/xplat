#include "xplat_link.h"

#define LINK_FLAG 0x7eu
#define LINK_ESCAPE 0x7du
#define LINK_MASK 0x20u
#define CRC_SEED 0xffffu

enum rx_state {
    WAIT_FLAG, READ_LENGTH, READ_DATA, READ_CRC_HIGH, READ_CRC_LOW,
    EXPECT_FLAG, DISCARD
};

static uint16_t crc_update(uint16_t crc, uint8_t octet)
{
    unsigned int bit;
    crc ^= (uint16_t)((uint16_t)octet << 8);
    for (bit = 0; bit < 8; ++bit) {
        if ((crc & 0x8000u) != 0u) {
            crc = (uint16_t)((crc << 1) ^ 0x1021u);
        } else {
            crc = (uint16_t)(crc << 1);
        }
    }
    return crc;
}

static size_t encoded_size(uint8_t octet)
{
    return octet == LINK_FLAG || octet == LINK_ESCAPE ? 2u : 1u;
}

static uint8_t *put_octet(uint8_t *cursor, uint8_t octet)
{
    if (encoded_size(octet) == 2u) {
        *cursor++ = LINK_ESCAPE;
        octet ^= LINK_MASK;
    }
    *cursor++ = octet;
    return cursor;
}

size_t xplat_link_encode(const uint8_t *payload, size_t length,
                         uint8_t *out, size_t capacity)
{
    size_t i;
    size_t needed;
    uint16_t crc;
    uint8_t *cursor;
    if (length > UINT8_MAX || (length != 0 && payload == NULL) || out == NULL) {
        return 0;
    }
    crc = crc_update(CRC_SEED, (uint8_t)length);
    needed = 2 + encoded_size((uint8_t)length);
    for (i = 0; i < length; ++i) {
        crc = crc_update(crc, payload[i]);
        needed += encoded_size(payload[i]);
    }
    needed += encoded_size((uint8_t)(crc >> 8)) + encoded_size((uint8_t)crc);
    if (needed > capacity) {
        return 0;
    }

    cursor = out;
    *cursor++ = LINK_FLAG;
    cursor = put_octet(cursor, (uint8_t)length);
    for (i = 0; i < length; ++i) {
        cursor = put_octet(cursor, payload[i]);
    }
    cursor = put_octet(cursor, (uint8_t)(crc >> 8));
    cursor = put_octet(cursor, (uint8_t)crc);
    *cursor = LINK_FLAG;
    return needed;
}

int xplat_link_init(xplat_link_rx *rx, uint8_t *buffer, size_t capacity)
{
    if (rx == NULL || capacity > UINT8_MAX || (capacity != 0 && buffer == NULL)) {
        return 0;
    }
    rx->buffer = buffer;
    rx->capacity = (uint8_t)capacity;
    rx->crc = CRC_SEED;
    rx->expected = 0;
    rx->used = 0;
    rx->state = WAIT_FLAG;
    rx->escaped = 0;
    return 1;
}

static xplat_link_event on_flag(xplat_link_rx *rx, size_t *frame_length)
{
    xplat_link_event event = XPLAT_LINK_MORE;
    if (rx->state == EXPECT_FLAG && !rx->escaped) {
        if (frame_length != NULL) {
            *frame_length = rx->used;
        }
        event = XPLAT_LINK_FRAME;
    } else if (rx->escaped || (rx->state != WAIT_FLAG && rx->state != READ_LENGTH
                               && rx->state != DISCARD)) {
        event = XPLAT_LINK_BAD_FRAME;
    }
    rx->state = READ_LENGTH;
    rx->escaped = 0;
    rx->used = 0;
    rx->crc = CRC_SEED;
    return event;
}

xplat_link_event xplat_link_feed(xplat_link_rx *rx, uint8_t octet,
                                 size_t *frame_length)
{
    if (octet == LINK_FLAG) {
        return on_flag(rx, frame_length);
    }
    if (rx->state == WAIT_FLAG || rx->state == DISCARD) {
        return XPLAT_LINK_MORE;
    }
    if (rx->escaped) {
        rx->escaped = 0;
        if (octet != (LINK_ESCAPE ^ LINK_MASK) && octet != (LINK_FLAG ^ LINK_MASK)) {
            rx->state = DISCARD;
            return XPLAT_LINK_BAD_FRAME;
        }
        octet ^= LINK_MASK;
    } else if (octet == LINK_ESCAPE) {
        rx->escaped = 1;
        return XPLAT_LINK_MORE;
    }

    switch (rx->state) {
    case READ_LENGTH:
        if (octet > rx->capacity) {
            rx->state = DISCARD;
            return XPLAT_LINK_OVERSIZE;
        }
        rx->expected = octet;
        rx->crc = crc_update(rx->crc, octet);
        rx->state = octet == 0 ? READ_CRC_HIGH : READ_DATA;
        break;
    case READ_DATA:
        rx->buffer[rx->used++] = octet;
        rx->crc = crc_update(rx->crc, octet);
        if (rx->used == rx->expected) {
            rx->state = READ_CRC_HIGH;
        }
        break;
    case READ_CRC_HIGH:
        if (octet == (uint8_t)(rx->crc >> 8)) {
            rx->state = READ_CRC_LOW;
            break;
        }
        rx->state = DISCARD;
        return XPLAT_LINK_BAD_FRAME;
    case READ_CRC_LOW:
        if (octet == (uint8_t)rx->crc) {
            rx->state = EXPECT_FLAG;
            break;
        }
        rx->state = DISCARD;
        return XPLAT_LINK_BAD_FRAME;
    default:
        rx->state = DISCARD;
        return XPLAT_LINK_BAD_FRAME;
    }
    return XPLAT_LINK_MORE;
}
