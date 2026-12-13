#include "xp_i2c.h"
#include "xp_spi.h"
#include <stdint.h>

volatile unsigned steps;

int main(void) {
    const uint8_t tx[3] = {0x19, 0xa6, 0x47};
    uint8_t rx[3] = {0};
    if (xp_spi_open())
        return 1;
    for (unsigned i = 0; i < 3; ++i) {
        if (xp_spi_transfer(&tx[i], &rx[i], 1, 5) ||
            rx[i] != (uint8_t)(tx[i] ^ 0x5a))
            return 2;
        ++steps;
    }
    if (xp_spi_close() || xp_i2c_open())
        return 3;
    if (xp_i2c_write(0x48, tx, 3, 5) || xp_i2c_read(0x48, rx, 3, 5))
        return 4;
    for (unsigned i = 0; i < 3; ++i) {
        if (rx[i] != tx[i])
            return 5;
        ++steps;
    }
    return xp_i2c_close();
}
