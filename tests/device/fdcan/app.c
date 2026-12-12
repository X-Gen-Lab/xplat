#include "xp_can.h"
volatile unsigned steps;
int main(void) {
    xp_can_frame frame = {0x123, XP_CAN_FD | XP_CAN_BRS, 64, {0x42}};
    if (xp_can_send(&frame) != -1 || xp_can_take(&frame) != -1 ||
        xp_can_open((xp_can_mode)2) != -1 || xp_can_close() != -1)
        return 1;
    ++steps;
    /* This model tags the peripheral but does not acknowledge INIT.
     * No successful loopback is expected on an absent controller. */
    if (xp_can_open(XP_CAN_LOOPBACK) != -1 || !xp_can_close())
        return 2;
    ++steps;
    if (xp_can_open(XP_CAN_LOOPBACK) != -1 || xp_can_send(&frame) != -1 ||
        xp_can_take(&frame) != -1)
        return 3;
    ++steps;
    return 0;
}
