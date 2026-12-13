#include "xp_can.h"
int main(void) {
    xp_can_frame frame = {0x1abcde, XP_CAN_EXTENDED, 2, {0xaa, 0x55}}, received;
    if (xp_can_open(XP_CAN_LOOPBACK) || xp_can_send(&frame) != 1)
        return 1;
    frame.flags |= XP_CAN_FD;
    if (xp_can_send(&frame) != -1)
        return 2;
    for (unsigned n = 0; n < 65536; ++n) {
        int result = xp_can_take(&received);
        if (result == 1 && received.id == frame.id &&
            received.flags == XP_CAN_EXTENDED && received.length == 2 &&
            received.data[0] == 0xaa && received.data[1] == 0x55)
            return xp_can_close();
        if (result)
            return 3;
    }
    return 4;
}
