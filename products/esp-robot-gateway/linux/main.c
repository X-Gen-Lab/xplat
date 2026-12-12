#define _POSIX_C_SOURCE 200809L
#include "gateway.h"
#include "xp_connection.h"

#include <arpa/inet.h>
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum {
    POLL_MS = 20,
    DIAL_MS = 2000,
    RETRY_MS = 50,
    MAX_RETRY_MS = 2000,
    SEND_MS = 2000
};
typedef struct {
    robot_gateway gateway;
    xp_connection connection;
    int listener, collector;
    unsigned dirty, next;
    robot_sample sending;
    char line[160];
    size_t sent, length;
    uint32_t started, coalesced;
} server;

static volatile sig_atomic_t stopping;

static void stop(int signal_number) {
    (void)signal_number;
    stopping = 1;
}

static uint32_t now_ms(void) {
    struct timespec stamp;
    if (clock_gettime(CLOCK_MONOTONIC, &stamp)) {
        perror("CLOCK_MONOTONIC");
        exit(1);
    }
    return (uint32_t)stamp.tv_sec * 1000u + (uint32_t)stamp.tv_nsec / 1000000u;
}

static bool load(const char* path, robot_config* config) {
    uint8_t raw[ROBOT_CONFIG_SIZE + 1];
    FILE* in = fopen(path, "rb");
    if (!in)
        return false;
    size_t length = fread(raw, 1, sizeof raw, in);
    bool ok = !ferror(in) && robot_config_read(config, raw, length);
    return !fclose(in) && ok;
}

static int store(const char* path, const char* port, const char* timeout) {
    uint8_t data[ROBOT_CONFIG_SIZE];
    char* end;
    unsigned long p = strtoul(port, &end, 10);
    if (*end || p > UINT16_MAX)
        return 2;
    unsigned long t = strtoul(timeout, &end, 10);
    if (*end || t > UINT16_MAX ||
        !robot_config_write((robot_config){t, p}, data))
        return 2;
    char temp[4096];
    int name = snprintf(temp, sizeof temp, "%s.XXXXXX", path);
    if (name < 0 || (size_t)name >= sizeof temp)
        return 1;
    int fd = mkstemp(temp);
    if (fd < 0)
        return 1;
    bool ok =
        write(fd, data, sizeof data) == (ssize_t)sizeof data && fsync(fd) == 0;
    if (close(fd) != 0 || !ok || rename(temp, path) != 0) {
        unlink(temp);
        return 1;
    }
    return 0;
}

static struct sockaddr_in loopback(uint16_t port) {
    return (struct sockaddr_in){.sin_family = AF_INET,
                                .sin_port = htons(port),
                                .sin_addr = {htonl(INADDR_LOOPBACK)}};
}

/* One collector, one partial write, one latest value per node. A disconnect
 * restarts partial lines. Consumers use the boot and sequence to deduplicate.
 */
static void disconnect(server* s, int error, uint32_t now) {
    xp_connection_lost(&s->connection, s->connection.token, now, error);
    fprintf(stderr, "collector disconnected error=%d retry=%" PRIu32 "\n",
            error, s->connection.delay_ms);
    if (s->collector >= 0)
        close(s->collector);
    s->collector = -1;
    s->sent = s->length = 0;
}

static void connect_collector(server* s, uint32_t now) {
    xp_connection* link = &s->connection;
    uint32_t token = xp_connection_step(link, now);
    if (link->phase == XP_BACKOFF && s->collector >= 0)
        disconnect(s, link->error, now);
    if (!token)
        return;
    struct sockaddr_in target = loopback(s->gateway.config.collector_port);
    s->collector = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, IPPROTO_TCP);
    if (s->collector < 0) {
        disconnect(s, errno, now);
    } else if (connect(s->collector, (struct sockaddr*)&target,
                       sizeof target) == 0) {
        xp_connection_ready(link, token, now);
    } else if (errno != EINPROGRESS) {
        disconnect(s, errno, now);
    }
}

static void flush(server* s, uint32_t now) {
    if (!s->length) {
        if (!s->dirty)
            return;
        unsigned index = s->next;
        while (!(s->dirty & (1u << index)))
            index = (index + 1) % ROBOT_NODES;
        s->next = (index + 1) % ROBOT_NODES;
        robot_sample sample = s->gateway.nodes[index].sample;
        int count = snprintf(s->line, sizeof s->line,
                             "{\"node\":%u,\"boot\":%u,\"sequence\":%" PRIu32
                             ",\"value\":%u,\"flags\":%u}\n",
                             sample.node, sample.boot, sample.sequence,
                             sample.value, sample.flags);
        if (count < 0 || (size_t)count >= sizeof s->line) {
            disconnect(s, EOVERFLOW, now);
            return;
        }
        s->sending = sample;
        s->length = (size_t)count;
        s->started = now;
    }
    ssize_t n = send(s->collector, s->line + s->sent, s->length - s->sent,
                     MSG_NOSIGNAL);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return;
    if (n <= 0) {
        disconnect(s, n < 0 ? errno : EPIPE, now);
        return;
    }
    s->sent += (size_t)n;
    if (s->sent == s->length) {
        unsigned index = s->sending.node - 1;
        robot_sample sample = s->gateway.nodes[index].sample;
        if (sample.boot == s->sending.boot &&
            sample.sequence == s->sending.sequence)
            s->dirty &= ~(1u << index);
        s->sent = s->length = 0;
    }
}

static void outbound(server* s, short events, uint32_t now) {
    xp_connection* link = &s->connection;
    if (s->collector < 0)
        return;
    if (s->length && now - s->started >= SEND_MS) {
        disconnect(s, ETIMEDOUT, now);
        return;
    }
    if (!events)
        return;
    int error = 0;
    socklen_t size = sizeof error;
    if (getsockopt(s->collector, SOL_SOCKET, SO_ERROR, &error, &size))
        error = errno;
    /* This is a one-way collector. POLLIN is EOF or unexpected data. */
    if (error || events & (POLLIN | POLLERR | POLLHUP | POLLNVAL)) {
        disconnect(s, error ? error : ECONNRESET, now);
        return;
    }
    if (link->phase == XP_CONNECTING &&
        !xp_connection_ready(link, link->token, now)) {
        disconnect(s, ETIMEDOUT, now);
        return;
    }
    if (events & POLLOUT)
        flush(s, now);
}

static size_t status_report(const server* s, uint8_t* out, size_t capacity) {
    const robot_gateway* g = &s->gateway;
    const xp_connection* link = &s->connection;
    unsigned online = 0, faults = 0;
    uint32_t restarts = 0;
    for (unsigned i = 0; i < ROBOT_NODES; ++i) {
        if (g->nodes[i].online)
            online |= 1u << i;
        if (g->nodes[i].sample.flags & ROBOT_FAULT)
            faults |= 1u << i;
        restarts += g->nodes[i].restarts;
    }
    int n = snprintf(
        (char*)out, capacity,
        "{\"online\":%u,\"faults\":%u,\"accepted\":%" PRIu32
        ",\"invalid\":%" PRIu32 ",\"stale\":%" PRIu32 ",\"expired\":%" PRIu32
        ",\"restarts\":%" PRIu32 ",\"update_failures\":%" PRIu32
        ",\"collector\":%d,\"connects\":%" PRIu32 ",\"failures\":%" PRIu32
        ",\"error\":%d"
        ",\"pending\":%u,\"coalesced\":%" PRIu32 ",\"timeout_ms\":%u}\n",
        online, faults, g->accepted, g->invalid, g->stale, g->expired, restarts,
        g->failures, link->phase == XP_CONNECTED, link->connects,
        link->failures, link->error, s->dirty, s->coalesced,
        g->config.timeout_ms);
    return n > 0 && (size_t)n < capacity ? (size_t)n : 0;
}

static size_t ingest(server* s, uint8_t* input, size_t size, uint32_t now) {
    uint8_t payload[ROBOT_PAYLOAD], canonical[ROBOT_MAX_WIRE];
    xplat_link_rx rx;
    size_t length = 0;
    xplat_link_init(&rx, payload, sizeof payload);
    if (!size || size > ROBOT_MAX_WIRE)
        goto invalid;
    for (size_t i = 0; i < size; ++i) {
        xplat_link_event event = xplat_link_feed(&rx, input[i], &length);
        if (event != (i + 1 == size ? XPLAT_LINK_FRAME : XPLAT_LINK_MORE))
            goto invalid;
    }
    if (xplat_link_encode(payload, length, canonical, sizeof canonical) !=
            size ||
        memcmp(input, canonical, size))
        goto invalid;
    robot_result result = robot_receive(&s->gateway, payload, length, now);
    if (result == ROBOT_REJECT)
        return 0;
    if (result == ROBOT_ACCEPT) {
        unsigned bit = 1u << (payload[2] - 1);
        if (s->dirty & bit)
            ++s->coalesced;
        s->dirty |= bit;
        fprintf(stderr, "sample node=%u flags=%u accepted=%" PRIu32 "\n",
                payload[2], payload[3], s->gateway.accepted);
    }
    return size;
invalid:
    ++s->gateway.invalid;
    return 0;
}

static void inbound(server* s, uint32_t now) {
    struct sockaddr_in peer;
    socklen_t length = sizeof peer;
    uint8_t buffer[512];
    ssize_t size = recvfrom(s->listener, buffer, ROBOT_MAX_WIRE + 1,
                            MSG_DONTWAIT, (struct sockaddr*)&peer, &length);
    if (size < 0)
        return;
    size_t count = size == 6 && !memcmp(buffer, "STATUS", 6)
                       ? status_report(s, buffer, sizeof buffer)
                       : ingest(s, buffer, (size_t)size, now);
    if (count && sendto(s->listener, buffer, count, MSG_DONTWAIT,
                        (struct sockaddr*)&peer, length) != (ssize_t)count)
        perror("UDP reply");
}

static int serve(server* s) {
    struct sockaddr_in address = loopback(0);
    socklen_t length = sizeof address;
    struct sigaction action = {.sa_handler = stop};
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGTERM, &action, NULL) || sigaction(SIGINT, &action, NULL) ||
        bind(s->listener, (struct sockaddr*)&address, length) ||
        getsockname(s->listener, (struct sockaddr*)&address, &length))
        return 1;
    printf("Gateway ready port=%u\n", ntohs(address.sin_port));
    fflush(stdout);
    while (!stopping) {
        connect_collector(s, now_ms());
        bool write_ready = s->connection.phase == XP_CONNECTING || s->dirty;
        struct pollfd fds[] = {
            {s->listener, POLLIN, 0},
            {s->collector, POLLIN | (write_ready ? POLLOUT : 0), 0}};
        if (poll(fds, 2, POLL_MS) < 0) {
            if (errno == EINTR)
                continue;
            return 1;
        }
        if (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL))
            return 1;
        uint32_t now = now_ms();
        unsigned expired = robot_expire(&s->gateway, now);
        if (expired) {
            fprintf(stderr, "heartbeat timeout mask=%u\n", expired);
            /* Never replay expired telemetry to a recovering collector.
             * A partial record must end with EOF, not the next node's line. */
            s->dirty &= ~expired;
            if (s->length && (expired & (1u << (s->sending.node - 1)))) {
                if (s->sent)
                    disconnect(s, ETIMEDOUT, now);
                else
                    s->length = 0;
            }
        }
        outbound(s, fds[1].revents, now);
        if (fds[0].revents & POLLIN)
            inbound(s, now);
    }
    return 0;
}

int main(int argc, char** argv) {
    server instance = {.listener = -1, .collector = -1};
    robot_config config;
    if (!robot_self_check())
        return 1;
    if (argc == 1)
        return 0;
    if (argc == 5 && !strcmp(argv[1], "config"))
        return store(argv[2], argv[3], argv[4]);
    if (argc != 3 || strcmp(argv[1], "serve")) {
        fputs("Usage  gateway config FILE TCP_PORT TIMEOUT_MS or gateway serve "
              "FILE\n",
              stderr);
        return 2;
    }
    if (!load(argv[2], &config) ||
        !robot_gateway_init(&instance.gateway, config) ||
        !xp_connection_init(&instance.connection, DIAL_MS, RETRY_MS,
                            MAX_RETRY_MS)) {
        fputs("Gateway configuration rejected\n", stderr);
        return 2;
    }
    instance.listener = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (instance.listener < 0)
        return 1;
    int status = serve(&instance);
    xp_connection_cancel(&instance.connection);
    if (instance.collector >= 0 && close(instance.collector))
        status = 1;
    if (close(instance.listener))
        status = 1;
    return status;
}
