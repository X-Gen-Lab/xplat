#define _POSIX_C_SOURCE 200809L
#include "port.h"
#include "rt_execution.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>

int rt_execute(rt_work_fn work, void* context, uint16_t idle_ms) {
    rt_port port = {STDIN_FILENO, STDOUT_FILENO, 0};
    int in_flags = fcntl(port.in, F_GETFL);
    int out_flags = fcntl(port.out, F_GETFL);
    int result = 1;
    struct sigaction previous, ignore = {0};
    if (!work || !idle_ms || idle_ms > 32767 || in_flags < 0 || out_flags < 0)
        return 1;
    ignore.sa_handler = SIG_IGN;
    if (sigemptyset(&ignore.sa_mask) < 0 ||
        sigaction(SIGPIPE, &ignore, &previous) < 0)
        return 1;
    if (fcntl(port.in, F_SETFL, in_flags | O_NONBLOCK) < 0)
        goto restore_signal;
    if (fcntl(port.out, F_SETFL, out_flags | O_NONBLOCK) < 0)
        goto restore_input;
    for (;;) {
        rt_interest next = work(context, &port);
        struct pollfd event = {next == RT_WORK_WAIT_TX ? port.out : port.in,
                               next == RT_WORK_WAIT_TX ? POLLOUT : POLLIN, 0};
        if (next == RT_WORK_DONE) {
            result = 0;
            break;
        }
        if (next == RT_WORK_FAILED)
            break;
        if ((next == RT_WORK_WAIT_TX || next == RT_WORK_WAIT_RX) &&
            poll(&event, 1, idle_ms) < 0 && errno != EINTR)
            break;
    }
    if (fcntl(port.out, F_SETFL, out_flags) < 0)
        result = 1;
restore_input:
    if (fcntl(port.in, F_SETFL, in_flags) < 0)
        result = 1;
restore_signal:
    if (sigaction(SIGPIPE, &previous, NULL) < 0)
        result = 1;
    return result;
}
