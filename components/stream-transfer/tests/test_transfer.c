/* Scripted nonblocking transport. Only RT_OK commits a byte to the wire. */
#include "rt_stream.h"
#include "xp_transfer.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>

struct rt_port {
    rt_io next;
    uint8_t bytes[32];
    size_t calls, accepted;
};

rt_io rt_read(rt_port* port, uint8_t* octet) {
    ++port->calls;
    *octet = 0xee; /* A provider may touch its output on LOST. */
    if (port->next == RT_OK) {
        assert(port->accepted < sizeof port->bytes);
        *octet = port->bytes[port->accepted++];
    }
    return port->next;
}

rt_io rt_write(rt_port* port, uint8_t octet) {
    ++port->calls;
    if (port->next == RT_OK) {
        assert(port->accepted < sizeof port->bytes);
        port->bytes[port->accepted++] = octet;
    }
    return port->next;
}

static uint32_t random_word(uint32_t* seed) {
    *seed = *seed * UINT32_C(1664525) + UINT32_C(1013904223);
    return *seed;
}

/* Each seed drives one read or write across a different budget/WAIT schedule.
 * A reference prefix and two sentinel octets check ownership and bounds. */
static void replay(unsigned seed, int writing) {
    struct rt_port port = {RT_OK, {0}, 0, 0};
    uint8_t guarded[18];
    uint8_t input[16];
    uint32_t rng = seed;
    unsigned i;
    size_t length = seed % 17u;
    size_t accepted = 0;
    xp_transfer_t transfer = {0};
    xp_transfer_result_t result;
    const uint32_t start = UINT32_MAX - 4u;
    memset(guarded, 0xaa, sizeof guarded);
    for (i = 0; i < sizeof input; ++i)
        input[i] = (uint8_t)(random_word(&rng) >> 24);
    if (!writing)
        memcpy(port.bytes, input, sizeof input);
    result =
        writing ? xp_transfer_write(&transfer, input, length, start, 1000)
                : xp_transfer_read(&transfer, guarded + 1, length, start, 1000);
    for (i = 0; i < 128 && result != XP_TRANSFER_DONE; ++i) {
        uint32_t bits = random_word(&rng);
        size_t budget = (bits >> 16) % 6u;
        size_t remaining = length - accepted;
        size_t old_calls = port.calls;
        port.next = (bits >> 24) % 3u ? RT_OK : RT_WAIT;
        result = xp_transfer_step(&transfer, &port, start + i, budget);
        assert(port.calls - old_calls <= budget);
        if (port.next == RT_OK)
            accepted += remaining < budget ? remaining : budget;
        assert(transfer.count == accepted);
        assert(port.accepted == accepted);
        assert(memcmp(input, writing ? port.bytes : guarded + 1, accepted) ==
               0);
        if (!writing && accepted < sizeof input)
            assert(guarded[accepted + 1u] == 0xaa);
        assert(guarded[0] == 0xaa && guarded[17] == 0xaa);
    }
    assert(result == XP_TRANSFER_DONE && accepted == length);
}

static void boundaries(void) {
    xp_transfer_t transfer = {0};
    struct rt_port port = {RT_OK, {3, 4, 5}, 0, 0};
    uint8_t data[3] = {17, 17, 17};
    const uint32_t start = UINT32_MAX - 1u;
    const rt_io failures[] = {RT_LOST, RT_END, RT_FAULT};
    const xp_transfer_result_t outcomes[] = {XP_TRANSFER_LOST, XP_TRANSFER_END,
                                             XP_TRANSFER_FAULT};
    size_t i;
    assert(xp_transfer_step(&transfer, &port, start, 10) == XP_TRANSFER_IDLE);
    assert(xp_transfer_read(NULL, data, 1, start, 4) == XP_TRANSFER_INVALID);
    assert(xp_transfer_read(&transfer, NULL, 1, start, 4) ==
           XP_TRANSFER_INVALID);
    assert(xp_transfer_write(&transfer, NULL, 1, start, 4) ==
           XP_TRANSFER_INVALID);
    assert(xp_transfer_cancel(NULL) == XP_TRANSFER_INVALID);
    assert(xp_transfer_step(NULL, &port, start, 1) == XP_TRANSFER_INVALID);
    assert(xp_transfer_read(&transfer, NULL, 0, start, 0) == XP_TRANSFER_DONE);
    assert(xp_transfer_write(&transfer, NULL, 0, start, 0) == XP_TRANSFER_DONE);
    assert(xp_transfer_read(&transfer, data, sizeof data, start, 4) ==
           XP_TRANSFER_READY);
    assert(xp_transfer_write(&transfer, data, 1, start, 4) == XP_TRANSFER_BUSY);
    assert(xp_transfer_step(&transfer, NULL, start, 1) == XP_TRANSFER_INVALID);
    assert(xp_transfer_step(&transfer, &port, start, 0) == XP_TRANSFER_READY);
    assert(xp_transfer_step(&transfer, &port, start, 1) == XP_TRANSFER_READY);
    port.next = RT_WAIT;
    assert(xp_transfer_step(&transfer, &port, 1, 30) == XP_TRANSFER_WAIT);
    assert(xp_transfer_read(&transfer, data, 1, 1, 4) == XP_TRANSFER_BUSY);
    assert(xp_transfer_step(&transfer, &port, 2, 0) == XP_TRANSFER_TIMEOUT);
    assert(xp_transfer_step(&transfer, NULL, 3, 1) == XP_TRANSFER_TIMEOUT);
    assert(port.calls == 2 && transfer.count == 1 && data[0] == 3 &&
           data[1] == 17);
    for (i = 0; i < sizeof failures / sizeof failures[0]; ++i) {
        port.next = failures[i];
        assert(xp_transfer_read(&transfer, data + 1, 2, 0, 5) ==
               XP_TRANSFER_READY);
        assert(xp_transfer_step(&transfer, &port, 1, 2) == outcomes[i]);
        assert(xp_transfer_cancel(&transfer) == outcomes[i]);
        assert(transfer.count == 0 && data[1] == 17);
    }
    port.next = RT_OK;
    assert(xp_transfer_write(&transfer, data, 3, 0, 1) == XP_TRANSFER_READY);
    assert(xp_transfer_step(&transfer, &port, 0, 1) == XP_TRANSFER_READY);
    assert(xp_transfer_cancel(&transfer) == XP_TRANSFER_CANCELLED);
    assert(xp_transfer_step(&transfer, &port, 0, 10) == XP_TRANSFER_CANCELLED);
    assert(transfer.count == 1 && port.calls == 6);
    assert(xp_transfer_write(&transfer, data, 3, 0, 0) == XP_TRANSFER_READY);
    assert(xp_transfer_step(&transfer, &port, 0, 1) == XP_TRANSFER_TIMEOUT);
}

static void write_fault_after_progress(void) {
    const uint8_t record[] = {0xc3, 0x00, 0x7e};
    struct rt_port port = {RT_OK, {0}, 0, 0};
    xp_transfer_t transfer = {0};
    assert(xp_transfer_write(&transfer, record, sizeof record, 0, 50) ==
           XP_TRANSFER_READY);
    assert(xp_transfer_step(&transfer, &port, 1, 1) == XP_TRANSFER_READY);
    port.next = RT_FAULT;
    assert(xp_transfer_step(&transfer, &port, 2, 4) == XP_TRANSFER_FAULT);
    assert(transfer.count == 1 && port.accepted == 1 &&
           port.bytes[0] == record[0]);
    port.next = RT_OK;
    assert(xp_transfer_step(&transfer, &port, 3, 4) == XP_TRANSFER_FAULT);
    assert(xp_transfer_cancel(&transfer) == XP_TRANSFER_FAULT);
    assert(transfer.count == 1 && port.calls == 2 && port.accepted == 1);
}

static void independent_channels(void) {
    xp_transfer_t first = {0}, second = {0};
    struct rt_port left = {RT_WAIT, {0}, 0, 0}, right = {RT_OK, {0x31}, 0, 0};
    uint8_t incoming = 0;
    const uint8_t outgoing = 0xe2;
    assert(xp_transfer_read(&first, &incoming, 1, 10, 5) == XP_TRANSFER_READY);
    assert(xp_transfer_write(&second, &outgoing, 1, 10, 5) ==
           XP_TRANSFER_READY);
    assert(xp_transfer_step(&second, &left, 11, 2) == XP_TRANSFER_WAIT);
    assert(xp_transfer_step(&first, &right, 12, 2) == XP_TRANSFER_DONE);
    assert(incoming == 0x31 && second.count == 0);
    left.next = RT_OK;
    assert(xp_transfer_step(&second, &left, 13, 2) == XP_TRANSFER_DONE);
    assert(left.bytes[0] == outgoing && left.accepted == 1);
}

int main(void) {
    unsigned i;
    boundaries();
    write_fault_after_progress();
    independent_channels();
    for (i = 0; i < 1024; ++i) {
        replay(i, 0);
        replay(i, 1);
    }
    return 0;
}
