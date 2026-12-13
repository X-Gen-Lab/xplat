#include "xp_serial.h"
#include <stddef.h>

volatile unsigned steps;
int main(void) {
    uint8_t byte = 42;
    if (!xp_serial_open(0) || xp_serial_try_read(&byte) != -1 ||
        xp_serial_try_write(byte) != -1 || !xp_serial_close())
        return 1;
    ++steps;
    if (xp_serial_open(115200) || !xp_serial_open(9600))
        return 2;
    ++steps;
    if (xp_serial_try_read(&byte) != 0 || byte != 42 ||
        xp_serial_try_read(NULL) != -1 || !xp_serial_send(NULL, 1, 1) ||
        !xp_serial_send(&byte, 1, 0))
        return 3;
    ++steps;
    if (xp_serial_try_write(byte) != 1 || xp_serial_send(&byte, 1, 5))
        return 4;
    ++steps;
    if (!xp_serial_receive(&byte, 1, 2) || byte != 42)
        return 5;
    ++steps;
    if (xp_serial_close() || !xp_serial_close() || xp_serial_open(57600) ||
        xp_serial_close())
        return 6;
    ++steps;
    return 0;
}
