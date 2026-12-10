#ifndef XPLAT_RUNTIME_LINUX_PORT_H
#define XPLAT_RUNTIME_LINUX_PORT_H
#include "rt_gpio.h"
#include "rt_stream.h"
#include "rt_time.h"

struct rt_port {
    int in, out;
    int gpio_level;
};

#endif
