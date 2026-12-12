#include "drive.h"
#include "xplat_checksum_crc16.h"

static uint32_t field(const uint8_t* p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
           (uint32_t)p[3] << 24;
}

size_t drive_encode(const drive_message* m, uint8_t* wire) {
    uint16_t crc = XPLAT_CHECKSUM_CRC16_INIT;
    if (!m || !wire || m->node < POWER || m->node > RIGHT ||
        m->type < CONNECT || m->type > REPORT)
        return 0;
    uint8_t body[BODY_SIZE] = {'R',
                               1,
                               m->node,
                               m->type,
                               (uint8_t)m->session,
                               (uint8_t)(m->session >> 8)};
    for (unsigned i = 0; i < 4; i++)
        body[6 + i] = (uint8_t)(m->ticket >> (8 * i));
    if (!xplat_velocity_encode(&m->velocity, body + 10, 8) ||
        !xplat_checksum_crc16_update(&crc, body, 18))
        return 0;
    body[18] = (uint8_t)crc;
    body[19] = (uint8_t)(crc >> 8);
    return xplat_link_encode(body, sizeof body, wire, WIRE_SIZE);
}

bool drive_decode(const uint8_t* data, size_t size, drive_message* result) {
    drive_message m;
    uint16_t crc = XPLAT_CHECKSUM_CRC16_INIT;
    if (!data || !result || size != BODY_SIZE || data[0] != 'R' ||
        data[1] != 1 || data[2] < POWER || data[2] > RIGHT ||
        data[3] < CONNECT || data[3] > REPORT ||
        !xplat_checksum_crc16_update(&crc, data, 18) ||
        data[18] != (uint8_t)crc || data[19] != (uint8_t)(crc >> 8) ||
        !xplat_velocity_decode(data + 10, 8, &m.velocity))
        return false;
    m.node = data[2];
    m.type = data[3];
    m.session = (uint16_t)(data[4] | ((uint16_t)data[5] << 8));
    m.ticket = field(data + 6);
    *result = m;
    return true;
}

enum { HELLO, ENABLE, SETPOINT, HALT, FAULT, EVENT_COUNT };
#define X XPLAT_FSM_NO_TRANSITION
static const uint8_t transitions[] = {
    READY,   X,       X,     OFFLINE, TRIPPED, READY,   ARMED,  X, OFFLINE,
    TRIPPED, READY,   X,     RUNNING, OFFLINE, TRIPPED, READY,  X, RUNNING,
    OFFLINE, TRIPPED, READY, X,       X,       TRIPPED, TRIPPED};
#undef X

bool controller_start(controller* s, uint8_t node, uint32_t ticket) {
    if (!s || node < POWER || node > RIGHT || !ticket)
        return false;
    *s = (controller){.node = node, .ticket = ticket};
    return xplat_fsm_init(&s->fsm, transitions, sizeof transitions, 5,
                          EVENT_COUNT, OFFLINE);
}

void controller_tick(controller* s, uint32_t now, bool fault) {
    if (fault) {
        xplat_fsm_step(&s->fsm, FAULT);
        s->demand = 0;
    } else if (s->fsm.state != OFFLINE && s->fsm.state != TRIPPED &&
               now - s->last >= LEASE_MS) {
        ++s->timeouts;
        xplat_fsm_step(&s->fsm, HALT);
        s->demand = 0;
    }
}

bool controller_accept(controller* s, const drive_message* m, uint32_t now) {
    controller_tick(s, now, false);
    if (!m || m->node != s->node || m->type == REPORT)
        return false;
    uint32_t distance = m->velocity.sequence - s->sequence;
    uint16_t sessions = (uint16_t)(m->session - s->session);
    int32_t speed = m->velocity.linear;
    int32_t turn = m->velocity.angular;
    int32_t wheel = speed + (s->node == LEFT ? -turn : turn) / 4;
    if (m->type == STOP) {
        xplat_fsm_step(&s->fsm, HALT);
        s->demand = 0;
        return true;
    }
    if (!m->session || (m->type != DRIVE && (speed || turn)))
        goto rejected;
    if (m->type == CONNECT) {
        if (m->ticket || (s->session && (!sessions || sessions > INT16_MAX)))
            goto rejected;
        xplat_fsm_step(&s->fsm, HELLO);
        s->session = m->session;
        s->demand = 0;
    } else {
        if (sessions || s->ticket != m->ticket || !distance ||
            distance > INT32_MAX || (m->type != ARM && m->type != DRIVE))
            goto rejected;
        if (speed < 0 || speed > 500 || turn < -400 || turn > 400 ||
            wheel < 0 || wheel > 600) {
            controller_tick(s, now, true);
            goto rejected;
        }
        if (!xplat_fsm_step(&s->fsm, m->type == ARM ? ENABLE : SETPOINT))
            goto rejected;
        s->demand = (uint16_t)wheel;
    }
    s->last = now;
    s->sequence = m->velocity.sequence;
    s->ticket += 1;
    if (!s->ticket)
        ++s->ticket;
    return true;
rejected:
    ++s->rejected;
    return false;
}

drive_message controller_status(const controller* s, uint16_t current) {
    return (drive_message){
        s->node,
        REPORT,
        s->session,
        s->ticket,
        {s->sequence, (int16_t)(current & 0x0fff), s->fsm.state}};
}
