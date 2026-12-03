#define _POSIX_C_SOURCE 200809L
#include "port.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int main(void) {
    int fds[2];
    uint8_t octet = 0;
    uint32_t start;
    struct timespec delay = {0, 2000000};
    assert(pipe(fds) == 0);
    rt_port port = {fds[0], fds[1], 0};
    assert(fcntl(port.in, F_SETFL, O_NONBLOCK) == 0);
    assert(fcntl(port.out, F_SETFL, O_NONBLOCK) == 0);
    assert(rt_read(&port, &octet) == RT_WAIT);
    assert(rt_write(&port, 0x7e) == RT_OK);
    assert(rt_read(&port, &octet) == RT_OK && octet == 0x7e);
    rt_gpio_write(&port, 1);
    assert(port.gpio_level == 1);
    rt_gpio_write(&port, 0);
    assert(port.gpio_level == 0);
    /* A full pipe forces the real provider's EAGAIN path. */
    rt_io status;
    do {
        status = rt_write(&port, 0x55);
    } while (status == RT_OK);
    assert(status == RT_WAIT);
    while (rt_read(&port, &octet) == RT_OK)
        assert(octet == 0x55);
    assert(rt_write(&port, 0x7d) == RT_OK);
    close(port.out);
    assert(rt_read(&port, &octet) == RT_OK && octet == 0x7d);
    assert(rt_read(&port, &octet) == RT_END);
    close(port.in);
    start = rt_now_ms(&port);
    while (nanosleep(&delay, &delay) < 0)
        assert(errno == EINTR);
    assert((uint32_t)(rt_now_ms(&port) - start) >= 1);
    puts("PASS Linux monotonic time, virtual GPIO, real pipe "
         "saturation/recovery and EOF");
    return 0;
}
