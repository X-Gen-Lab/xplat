#include "xplat_logger.h"
#include <assert.h>
#if XPLAT_LOG_ENABLED
struct observation {
    unsigned int calls;
    uint16_t id, value;
};
static void record(void* user, xplat_log_level level, uint16_t id,
                   uint16_t value) {
    struct observation* state = user;
    assert(level == XPLAT_LOG_ERROR);
    ++state->calls;
    state->id = id;
    state->value = value;
}
#endif
int main(void) {
#if XPLAT_LOG_ENABLED
    struct observation a = {0, 0, 0}, b = {0, 0, 0};
    xplat_logger first = {record, &a, XPLAT_LOG_WARN},
                 second = {record, &b, XPLAT_LOG_ERROR};
    xplat_logger silent = {NULL, NULL, XPLAT_LOG_DEBUG};
    XPLAT_LOG(&first, XPLAT_LOG_INFO, 1, 2);
    XPLAT_LOG(NULL, XPLAT_LOG_ERROR, 1, 2);
    XPLAT_LOG(&silent, XPLAT_LOG_ERROR, 1, 2);
    XPLAT_LOG(&first, XPLAT_LOG_ERROR, 17, 9);
    XPLAT_LOG(&second, XPLAT_LOG_ERROR, 300, 65535u);
    assert(a.calls == 1 && a.id == 17 && a.value == 9);
    assert(b.calls == 1 && b.id == 300 && b.value == 65535u);
#else
    int side_effect = 0;
    XPLAT_LOG(++side_effect, ++side_effect, ++side_effect, ++side_effect);
    assert(side_effect == 0);
#endif
    return 0;
}
