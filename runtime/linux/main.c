#define _POSIX_C_SOURCE 200809L
#include "port.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>

int main(void) {
    rt_port port = {STDIN_FILENO, STDOUT_FILENO, 0};
    rt_session session;
    uint8_t rx[32], tx[72];
    int in_flags = fcntl(port.in, F_GETFL);
    int out_flags = fcntl(port.out, F_GETFL);
    int result = 1;
    if (in_flags < 0 || out_flags < 0 || signal(SIGPIPE, SIG_IGN) == SIG_ERR)
        return 1;
    if (fcntl(port.in, F_SETFL, in_flags | O_NONBLOCK) < 0)
        return 1;
    if (fcntl(port.out, F_SETFL, out_flags | O_NONBLOCK) < 0)
        goto restore_input;
    if (!rt_session_init(&session, rx, sizeof(rx), tx, sizeof(tx)))
        goto restore_both;
    for (;;) {
        rt_io status = rt_step(&session, &port, 16);
        struct pollfd event = {session.tx_left ? port.out : port.in,
                               session.tx_left ? POLLOUT : POLLIN, 0};
        if (status == RT_END) {
            result = 0;
            break;
        }
        if (status == RT_FAULT)
            break;
        if (status == RT_WAIT && poll(&event, 1, RT_IDLE_MS) < 0 &&
            errno != EINTR)
            break;
    }
restore_both:
    if (fcntl(port.out, F_SETFL, out_flags) < 0)
        result = 1;
restore_input:
    if (fcntl(port.in, F_SETFL, in_flags) < 0)
        result = 1;
    return result;
}
