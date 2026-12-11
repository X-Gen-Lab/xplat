#include "session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

struct rt_port {
    const uint8_t* input;
    size_t left;
    uint8_t sent[64];
    size_t count;
    uint32_t now;
    int writable;
    int level;
};

uint32_t rt_now_ms(rt_port* p) {
    return p->now;
}
void rt_gpio_write(rt_port* p, int level) {
    p->level = level;
}
rt_io rt_read(rt_port* p, uint8_t* out) {
    if (!p->left)
        return RT_WAIT;
    *out = *p->input++;
    --p->left;
    return RT_OK;
}
rt_io rt_write(rt_port* p, uint8_t octet) {
    if (!p->writable)
        return RT_WAIT;
    assert(p->count < sizeof(p->sent));
    p->sent[p->count++] = octet;
    return RT_OK;
}
static void feed(rt_port* p, const uint8_t* data, size_t len) {
    p->input = data;
    p->left = len;
}
int main(void) {
    static const uint8_t abc[] = {0x7e, 3, 'a', 'b', 'c', 0x82, 0xca, 0x7e};
    static const uint8_t empty[] = {0x7e, 0, 0xe1, 0xf0, 0x7e};
    uint8_t rx1[3], rx2[3], tx1[14], tx2[14];
    rt_session a, b;
    rt_port pa = {0}, pb = {0};
    assert(!rt_session_init(&a, rx1, 3, tx1, sizeof(tx1) - 1));
    assert(rt_session_init(&a, rx1, 3, tx1, sizeof(tx1)));
    assert(rt_session_init(&b, rx2, 3, tx2, sizeof(tx2)));
    pa.now = UINT32_MAX - 14;
    feed(&pa, abc, 2);
    assert(rt_step(&a, &pa, 1) == RT_OK && pa.left == 1);
    assert(rt_step(&a, &pa, 1) == RT_OK && pa.left == 0);
    feed(&pb, empty, sizeof(empty));
    assert(rt_step(&b, &pb, 20) == RT_WAIT && b.tx_left == sizeof(empty));
    /* A 20 ms rollover gap is a valid inter-character gap. */
    pa.now = 5;
    feed(&pa, abc + 2, sizeof(abc) - 2);
    assert(rt_step(&a, &pa, 20) == RT_WAIT && a.tx_left == sizeof(abc));
    memset(rx1, 0xaa, sizeof rx1);
    pa.writable = pb.writable = 1;
    assert(rt_step(&a, &pa, 1) == RT_OK && pa.count == 1);
    assert(rt_step(&b, &pb, 20) == RT_WAIT && pb.count == sizeof(empty));
    assert(rt_step(&a, &pa, 20) == RT_WAIT && !a.tx_left);
    assert(!memcmp(pa.sent, abc, sizeof(abc)) &&
           !memcmp(pb.sent, empty, sizeof(empty)));
    assert(pa.level == 1 && pb.level == 1);
    /* The same rollover with a >=100 ms gap must discard only A's partial
     * frame. */
    pa.now = UINT32_MAX - 14;
    feed(&pa, abc, 2);
    assert(rt_step(&a, &pa, 20) == RT_WAIT);
    pa.now = 85;
    feed(&pa, abc + 2, sizeof(abc) - 2);
    assert(rt_step(&a, &pa, 20) == RT_WAIT && pa.count == sizeof(abc));
    feed(&pa, abc, sizeof(abc));
    assert(rt_step(&a, &pa, 32) == RT_WAIT && pa.count == 2 * sizeof(abc));
    assert(pa.level == 0 && pb.level == 1);
    puts("PASS budget, rollover, timeout, independent instances, short writes, "
         "TX buffer lifetime, GPIO");
    return 0;
}
