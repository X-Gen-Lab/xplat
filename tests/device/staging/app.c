#include "xp_staging.h"
volatile unsigned steps;

int main(void) {
    uint64_t value = 42;
    /* The model has no dual-bank option-byte state. No write or erase
     * request can pass the geometry check. Never issue an aligned write. */
    if (xp_staging_capacity() != 0)
        return 1;
    ++steps;
    if (xp_staging_read(0, &value) != -1 || value != 42)
        return 2;
    ++steps;
    if (xp_staging_program(1, 1) != -1 || xp_staging_erase(UINT32_MAX) != -1)
        return 3;
    ++steps;
    return 0;
}
