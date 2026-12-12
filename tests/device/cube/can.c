#include "xp_can.h"
#include <assert.h>
#include <stddef.h>
int main(void) {
    static const unsigned sizes[] = {0, 1,  2,  3,  4,  5,  6,  7,
                                     8, 12, 16, 20, 24, 32, 48, 64};
    xp_can_frame frame = {0};
    assert(xp_can_dlc(NULL) < 0);
    assert(xp_can_length(16) < 0);
    for (unsigned n = 0; n < 16; ++n)
        assert(xp_can_length(n) == (int)sizes[n]);
    for (unsigned flags = 0; flags < 256; ++flags)
        for (unsigned len = 0; len < 256; ++len) {
            frame.length = (uint8_t)len;
            frame.flags = (uint8_t)flags;
            frame.id = flags & XP_CAN_EXTENDED ? 0x1fffffffu : 0x7ff;
            int expected = -1;
            if (flags < 8 &&
                ((flags & XP_CAN_FD) || (!(flags & XP_CAN_BRS) && len <= 8)))
                for (unsigned n = 0; n < 16; ++n)
                    if (sizes[n] == len)
                        expected = (int)n;
            assert(xp_can_dlc(&frame) == expected);
            frame.id++;
            assert(xp_can_dlc(&frame) == -1);
        }
    return 0;
}
