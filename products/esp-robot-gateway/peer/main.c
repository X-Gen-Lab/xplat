#include "transport.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char** argv) {
    uint32_t args[6];
    const uint32_t max[] = {UINT16_MAX, ROBOT_NODES,
                            UINT16_MAX, UINT32_MAX,
                            UINT16_MAX, ROBOT_FAULT | ROBOT_UPDATE_FAILED};
    if (argc == 1)
        return !robot_self_check();
    if (argc != 7) {
        fputs("Usage  robot-peer PORT NODE BOOT SEQUENCE VALUE FLAGS\n",
              stderr);
        return 2;
    }
    for (unsigned i = 0; i < 6; ++i) {
        char* end;
        errno = 0;
        unsigned long value = strtoul(argv[i + 1], &end, 10);
        if (errno || *end || end == argv[i + 1] || value > max[i])
            return 2;
        args[i] = (uint32_t)value;
    }
    robot_sample sample = {args[1], args[5], args[2], args[3], args[4]};
    return robot_submit((uint16_t)args[0], sample);
}
