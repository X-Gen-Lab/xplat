#include "xp_can.h"

volatile unsigned steps;

int main(void) {
    xp_can_frame tx = {0x661, 0, 3, {0}};
    xp_can_frame rx;
    if (xp_can_open(XP_CAN_LOOPBACK))
        return 1;
    for (unsigned i = 0; i < 2; ++i) {
        if (i) {
            tx.id = 0x1abcd;
            tx.flags = XP_CAN_FD | XP_CAN_EXTENDED | XP_CAN_BRS;
            tx.length = 64;
        }
        for (unsigned j = 0; j < tx.length; ++j)
            tx.data[j] = (uint8_t)(0x21 + j);
        if (xp_can_take(&rx) != 0 || xp_can_send(&tx) != 1 ||
            xp_can_take(&rx) != 1)
            return 2;
        if (rx.id != tx.id || rx.flags != tx.flags || rx.length != tx.length)
            return 3;
        for (unsigned j = 0; j < tx.length; ++j)
            if (rx.data[j] != tx.data[j])
                return 4;
        ++steps;
    }
    return xp_can_close();
}
