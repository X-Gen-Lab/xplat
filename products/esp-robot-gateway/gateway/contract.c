#include "gateway.h"
#include <assert.h>
#include <string.h>

static robot_result deliver(robot_gateway* gateway, robot_sample sample,
                            uint32_t now) {
    uint8_t encoded[ROBOT_MAX_WIRE], payload[ROBOT_PAYLOAD];
    xplat_link_rx rx;
    size_t count = robot_frame(sample, encoded, sizeof encoded), length = 0;
    assert(count && xplat_link_init(&rx, payload, sizeof payload));
    for (size_t i = 0; i < count; i++) {
        xplat_link_event event = xplat_link_feed(&rx, encoded[i], &length);
        assert(event == (i + 1 == count ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE));
    }
    assert(length == ROBOT_PAYLOAD);
    return robot_receive(gateway, payload, length, now);
}

int main(void) {
    robot_gateway gateway;
    robot_config config = {100, 8883}, readback = {0};
    uint8_t record[ROBOT_CONFIG_SIZE];
    assert(robot_self_check());
    assert(!robot_gateway_init(&gateway, (robot_config){99, 1}));
    assert(robot_gateway_init(&gateway, config));
    assert(robot_config_write(config, record));
    assert(!robot_config_read(&readback, record, sizeof record - 1));
    for (size_t i = 0; i < sizeof record; ++i) {
        record[i] ^= 1;
        assert(!robot_config_read(&readback, record, sizeof record));
        assert(readback.collector_port == 0 && readback.timeout_ms == 0);
        record[i] ^= 1;
    }
    assert(robot_config_read(&readback, record, sizeof record));
    assert(readback.collector_port == 8883 && readback.timeout_ms == 100);
    assert(robot_receive(&gateway, NULL, 0, 0) == ROBOT_PROBE);
    uint8_t bad[ROBOT_PAYLOAD] = {'G', 1, 4};
    assert(robot_receive(&gateway, bad, sizeof bad, 0) == ROBOT_REJECT);
    bad[2] = 1;
    bad[3] = 4;
    assert(robot_receive(&gateway, bad, sizeof bad, 0) == ROBOT_REJECT);
    assert(gateway.invalid == 2 && !gateway.accepted);
    robot_sample input = {ROBOT_POWER, 0, UINT16_MAX, UINT32_MAX, 82};
    assert(deliver(&gateway, input, UINT32_MAX - 60) == ROBOT_ACCEPT);
    input.sequence = 0;
    assert(deliver(&gateway, input, UINT32_MAX - 50) == ROBOT_ACCEPT);
    input.sequence = 0x80000000u;
    assert(deliver(&gateway, input, 0) == ROBOT_REJECT);
    assert(!robot_expire(&gateway, 48));
    assert(robot_expire(&gateway, 49) == 1);
    assert(!robot_expire(&gateway, 50));
    input.boot = 0;
    input.flags = ROBOT_UPDATE_FAILED;
    assert(deliver(&gateway, input, 60) == ROBOT_ACCEPT);
    input.boot = UINT16_MAX;
    assert(deliver(&gateway, input, 61) == ROBOT_REJECT);
    assert(gateway.nodes[0].online && gateway.nodes[0].restarts == 1);
    assert(gateway.failures == 1 && gateway.expired == 1 &&
           gateway.stale == 2 && gateway.accepted == 3);
    return 0;
}
