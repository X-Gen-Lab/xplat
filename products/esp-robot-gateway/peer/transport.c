#define _POSIX_C_SOURCE 200809L
#include "transport.h"
#include <arpa/inet.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int robot_submit(uint16_t port, robot_sample sample) {
    uint8_t frame[ROBOT_MAX_WIRE], reply[ROBOT_MAX_WIRE + 1];
    size_t size = robot_frame(sample, frame, sizeof frame);
    struct sockaddr_in target = {.sin_family = AF_INET,
                                 .sin_port = htons(port),
                                 .sin_addr = {htonl(INADDR_LOOPBACK)}};
    if (!size || !port)
        return 2;
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0)
        return 1;
    struct pollfd event = {fd, POLLIN, 0};
    int valid = connect(fd, (struct sockaddr*)&target, sizeof target) == 0 &&
                send(fd, frame, size, 0) == (ssize_t)size &&
                poll(&event, 1, 1000) > 0 &&
                recv(fd, reply, sizeof reply, MSG_DONTWAIT) == (ssize_t)size &&
                !memcmp(frame, reply, size);
    return close(fd) || !valid;
}
