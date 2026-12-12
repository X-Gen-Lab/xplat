#include "xp_output.h"
#include "xp_periodic.h"

extern unsigned constructor_value(void);

volatile uint32_t xp_result;

static int update(void* context, uint32_t now_ms) {
    (void)context;
    if (xp_output_write((now_ms / 10U) & 1U))
        return -1;
    ++xp_result;
    return 0;
}

int main(void) {
    if (constructor_value() != 41 || xp_output_open())
        return -1;
    return xp_schedule(update, 0, 10);
}
