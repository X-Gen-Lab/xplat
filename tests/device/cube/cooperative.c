#include "xp_periodic.h"
#include <assert.h>
#include <stddef.h>
#include <xplat_cube.h>
counter clock_source;
counter* SysTick = &clock_source;
uint32_t tick = UINT32_MAX - 3;
unsigned masked, ipsr;

static int work(void* context, uint32_t now) {
    unsigned* calls = context;
    assert(!masked && now == *calls * 5 + 1);
    assert(xp_schedule(work, context, 10) == -1);
    ++*calls;
    if (*calls == 3)
        tick += 5;
    return 0;
}

int main(void) {
    unsigned calls = 0;
    assert(xp_schedule(work, &calls, 5) == -1);
    SysTick->CTRL = SysTick_CTRL_TICKINT_Msk;
    ipsr = 15;
    assert(xp_schedule(work, &calls, 5) == -1);
    ipsr = 0;
    assert(xp_schedule(NULL, NULL, 5) == -1);
    assert(xp_schedule(work, &calls, 0) == -1);
    assert(xp_schedule(work, &calls, 32768) == -1);
    assert(!calls && xp_schedule(work, &calls, 5) == -1);
    assert(!masked && calls == 3);
    assert(xp_schedule(work, &calls, 5) == -1);
    return 0;
}
