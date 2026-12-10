#include "xp_devices.h"

int main(void) {
    if (!xp_devices_init())
        return 1;
    portb_output_write(&xp_port_product_indicators_enable, 1);
    return 0;
}
