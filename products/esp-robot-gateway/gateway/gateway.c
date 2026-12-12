#include "gateway.h"
#include "xplat_codec.h"
#include "xplat_crc16.h"

static uint32_t read_field(const uint8_t* wire, unsigned width) {
    uint_least32_t value = 0;
    xplat_codec_read(wire, width, width, XPLAT_BIG_ENDIAN, &value);
    return value;
}

static void write_field(uint8_t* wire, unsigned width, uint32_t value) {
    xplat_codec_write(wire, width, width, XPLAT_BIG_ENDIAN, value);
}

static bool valid_config(robot_config config) {
    return config.timeout_ms >= 100 && config.timeout_ms <= 60000 &&
           config.collector_port;
}

bool robot_config_write(robot_config config, uint8_t out[ROBOT_CONFIG_SIZE]) {
    uint16_t crc = XPLAT_CRC16_INIT;
    if (!out || !valid_config(config))
        return false;
    out[0] = 'G';
    out[1] = 1;
    write_field(out + 2, 2, config.timeout_ms);
    write_field(out + 4, 2, config.collector_port);
    xplat_crc16_update(&crc, out, 6);
    write_field(out + 6, 2, crc);
    return true;
}

bool robot_config_read(robot_config* config, const uint8_t* data, size_t size) {
    uint16_t crc = XPLAT_CRC16_INIT;
    robot_config tmp;
    if (!config || !data || size != ROBOT_CONFIG_SIZE || data[0] != 'G' ||
        data[1] != 1)
        return false;
    xplat_crc16_update(&crc, data, 6);
    if (read_field(data + 6, 2) != crc)
        return false;
    tmp.timeout_ms = (uint16_t)read_field(data + 2, 2);
    tmp.collector_port = (uint16_t)read_field(data + 4, 2);
    if (!valid_config(tmp))
        return false;
    *config = tmp;
    return true;
}

bool robot_gateway_init(robot_gateway* gateway, robot_config config) {
    if (!gateway || !valid_config(config))
        return false;
    *gateway = (robot_gateway){.config = config};
    return true;
}

static bool valid_sample(robot_sample sample) {
    return sample.node >= ROBOT_POWER && sample.node <= ROBOT_NODES &&
           !(sample.flags & ~(ROBOT_FAULT | ROBOT_UPDATE_FAILED));
}

bool robot_payload(robot_sample sample, uint8_t out[ROBOT_PAYLOAD]) {
    if (!out || !valid_sample(sample))
        return false;
    out[0] = 'G';
    out[1] = 1;
    out[2] = sample.node;
    out[3] = sample.flags;
    write_field(out + 4, 2, sample.boot);
    write_field(out + 6, 4, sample.sequence);
    write_field(out + 10, 2, sample.value);
    return true;
}

size_t robot_frame(robot_sample sample, uint8_t* output, size_t capacity) {
    uint8_t wire[ROBOT_PAYLOAD];
    if (!robot_payload(sample, wire))
        return 0;
    return xplat_link_encode(wire, sizeof wire, output, capacity);
}

robot_result robot_receive(robot_gateway* gateway, const uint8_t* data,
                           size_t size, uint32_t now) {
    robot_sample incoming;
    robot_node* node;
    if (!gateway || (!data && size))
        return ROBOT_REJECT;
    if (size <= 3 && (!size || data[0] != 'G'))
        return ROBOT_PROBE;
    if (size != ROBOT_PAYLOAD || data[0] != 'G' || data[1] != 1) {
        ++gateway->invalid;
        return ROBOT_REJECT;
    }
    incoming = (robot_sample){
        data[2], data[3], (uint16_t)read_field(data + 4, 2),
        read_field(data + 6, 4), (uint16_t)read_field(data + 10, 2)};
    if (!valid_sample(incoming)) {
        ++gateway->invalid;
        return ROBOT_REJECT;
    }
    node = &gateway->nodes[incoming.node - 1];
    if (node->sample.node) {
        uint16_t boots = (uint16_t)(incoming.boot - node->sample.boot);
        uint32_t distance = incoming.sequence - node->sample.sequence;
        if (boots > INT16_MAX ||
            (!boots && (!distance || distance > INT32_MAX))) {
            ++gateway->stale;
            return ROBOT_REJECT;
        }
        if (boots)
            ++node->restarts;
    }
    node->sample = incoming;
    node->seen_ms = now;
    node->online = true;
    ++gateway->accepted;
    if (incoming.flags & ROBOT_UPDATE_FAILED)
        ++gateway->failures;
    return ROBOT_ACCEPT;
}

unsigned robot_expire(robot_gateway* gateway, uint32_t now) {
    unsigned mask = 0;
    for (unsigned i = 0; i < ROBOT_NODES; ++i) {
        robot_node* node = &gateway->nodes[i];
        if (node->online && now - node->seen_ms >= gateway->config.timeout_ms) {
            node->online = false;
            mask |= 1u << i;
            ++gateway->expired;
        }
    }
    return mask;
}

bool robot_self_check(void) {
    robot_gateway gateway;
    robot_config decoded;
    robot_sample startup = {ROBOT_CHASSIS, 0, 7, UINT32_MAX, 0x7e7d};
    uint8_t config[ROBOT_CONFIG_SIZE], frame[ROBOT_MAX_WIRE],
        payload[ROBOT_PAYLOAD];
    xplat_link_rx parser;
    size_t size = robot_frame(startup, frame, sizeof frame), count = 0;
    if (!size || !robot_config_write((robot_config){100, 8883}, config) ||
        !robot_config_read(&decoded, config, sizeof config) ||
        !robot_gateway_init(&gateway, decoded) ||
        !xplat_link_init(&parser, payload, sizeof payload))
        return false;
    for (size_t i = 0; i < size; ++i) {
        if (xplat_link_feed(&parser, frame[i], &count) !=
            (i + 1 == size ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE))
            return false;
    }
    return robot_receive(&gateway, payload, count, 0) == ROBOT_ACCEPT &&
           gateway.nodes[ROBOT_CHASSIS - 1].sample.value == startup.value &&
           robot_receive(&gateway, payload, count, 1) == ROBOT_REJECT &&
           robot_expire(&gateway, 100) == 2;
}
