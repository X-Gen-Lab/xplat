#define _POSIX_C_SOURCE 200809L
#include "port.h"
#include <errno.h>
#include <time.h>
#include <unistd.h>

uint32_t rt_now_ms(rt_port* port) {
    struct timespec stamp;
    (void)port;
    if (clock_gettime(CLOCK_MONOTONIC, &stamp) != 0)
        _exit(1);
    return (uint32_t)stamp.tv_sec * 1000u + (uint32_t)stamp.tv_nsec / 1000000u;
}
void rt_gpio_write(rt_port* port, int level) {
    port->gpio_level = level;
}

static rt_io io_status(ssize_t count) {
    if (count == 1)
        return RT_OK;
    if (count == 0)
        return RT_END;
    if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)
        return RT_WAIT;
    return RT_FAULT;
}
rt_io rt_read(rt_port* port, uint8_t* octet) {
    return io_status(read(port->in, octet, 1));
}
rt_io rt_write(rt_port* port, uint8_t octet) {
    ssize_t count = write(port->out, &octet, 1);
    return count == 0 ? RT_WAIT : io_status(count);
}
