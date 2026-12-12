#include "xp_capture.h"
#include "xp_edge.h"
#include "xp_i2c.h"
#include "xp_spi.h"
#include <stddef.h>

volatile unsigned steps;

int main(void) {
    uint32_t count = 10;
    uint16_t timestamp = 42;
    uint8_t tx[2] = {1, 2}, rx[2] = {0};
    if (!xp_edge_take(&count) || xp_edge_open() || !xp_edge_open() ||
        !xp_edge_take(NULL) || xp_edge_take(&count) || count)
        return 1;
    ++steps;
    if (xp_edge_close() || !xp_edge_close() || xp_edge_open() ||
        xp_edge_close())
        return 2;
    ++steps;
    if (xp_capture_take(&timestamp) != -1 || xp_capture_open() ||
        !xp_capture_open() || xp_capture_take(NULL) != -1 ||
        xp_capture_take(&timestamp) != 0 || timestamp != 42)
        return 3;
    ++steps;
    if (xp_capture_close() || !xp_capture_close() || xp_capture_open() ||
        xp_capture_close())
        return 4;
    ++steps;
    if (!xp_spi_transfer(tx, rx, 2, 1) || xp_spi_open() || !xp_spi_open() ||
        !xp_spi_transfer(tx, tx + 1, 2, 1) || !xp_spi_transfer(tx, rx, 2, 0))
        return 5;
    ++steps;
    int result = xp_spi_transfer(tx, rx, 2, 2);
    if ((result && result != -2) || xp_spi_close() || !xp_spi_close() ||
        xp_spi_open() || xp_spi_close())
        return 6;
    ++steps;
    if (!xp_i2c_write(0x48, tx, 2, 1) || xp_i2c_open() || !xp_i2c_open() ||
        !xp_i2c_write(0, tx, 2, 5) || !xp_i2c_read(0x78, rx, 2, 5) ||
        !xp_i2c_read(0x48, NULL, 2, 3))
        return 7;
    ++steps;
    /* The model has no I2C target at address 0x48. */
    result = xp_i2c_read(0x48, rx, 2, 2);
    if ((result != -2 && result != -3) || xp_i2c_close() || !xp_i2c_close() ||
        xp_i2c_open() || xp_i2c_close())
        return 8;
    ++steps;
    return 0;
}
