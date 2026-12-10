#include "xp_devices.h"

/* Product-defined endpoint names are bound through the generated header. */
int main(void) {
    if (!xp_devices_init()) {
        return 1;
    }
    while (!xp_uart_try_write(&xp_port_product_diagnostics_debug, 0x44U)) {
    }
    while (!xp_uart_try_write(&xp_port_product_diagnostics_motor, 0x4DU)) {
    }
    return 0;
}
