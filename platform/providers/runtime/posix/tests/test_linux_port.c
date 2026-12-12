#define _GNU_SOURCE
#include "port.h"
#include "rt_execution.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

static void application_handler(int sig) {
    (void)sig;
}

static rt_interest worker(void* arg, rt_port* port) {
    struct sigaction active;
    assert(sigaction(SIGPIPE, NULL, &active) == 0);
    assert(active.sa_handler == SIG_IGN);
    assert(fcntl(port->in, F_GETFL) & O_NONBLOCK);
    assert(fcntl(port->out, F_GETFL) & O_NONBLOCK);
    return *(rt_interest*)arg;
}

static void check_restored(int in, int out) {
    struct sigaction after;
    assert(fcntl(STDIN_FILENO, F_GETFL) == in);
    assert(fcntl(STDOUT_FILENO, F_GETFL) == out);
    assert(sigaction(SIGPIPE, NULL, &after) == 0);
    assert(after.sa_handler == application_handler &&
           (after.sa_flags & SA_RESTART));
    assert(sigismember(&after.sa_mask, SIGUSR1) == 1);
}

static void executor_cleanup(void) {
    struct sigaction original, handler = {0};
    rt_interest result[] = {RT_WORK_DONE, RT_WORK_FAILED};
    int in = fcntl(STDIN_FILENO, F_GETFL);
    int out = fcntl(STDOUT_FILENO, F_GETFL);
    handler.sa_handler = application_handler;
    handler.sa_flags = SA_RESTART;
    assert(sigemptyset(&handler.sa_mask) == 0);
    assert(sigaddset(&handler.sa_mask, SIGUSR1) == 0);
    assert(sigaction(SIGPIPE, &handler, &original) == 0);
    for (unsigned i = 0; i < sizeof result / sizeof result[0]; ++i) {
        assert(rt_execute(worker, &result[i], 5) ==
               (result[i] == RT_WORK_FAILED));
        check_restored(in, out);
    }
    /* An O_PATH descriptor allows F_GETFL and fails F_SETFL. Exercise both
     * partially initialized paths without calling the worker. */
    int path_fd = open("/dev/null", O_PATH);
    assert(path_fd >= 0);
    for (int fd = STDIN_FILENO; fd <= STDOUT_FILENO; ++fd) {
        int saved = dup(fd);
        assert(saved >= 0 && dup2(path_fd, fd) == fd);
        assert(rt_execute(worker, NULL, 5) != 0);
        assert(dup2(saved, fd) == fd && close(saved) == 0);
        check_restored(in, out);
    }
    assert(close(path_fd) == 0);
    assert(sigaction(SIGPIPE, &original, NULL) == 0);
}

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
    executor_cleanup();
    puts("PASS Linux monotonic time, virtual GPIO, real pipe "
         "saturation/recovery and EOF");
    return 0;
}
