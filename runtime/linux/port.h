#ifndef XPLAT_RUNTIME_LINUX_PORT_H
#define XPLAT_RUNTIME_LINUX_PORT_H
#include "session.h"

struct rt_port {
    int in, out;
    int gpio_level;
};

#endif
