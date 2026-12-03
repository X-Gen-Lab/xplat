#ifndef XPLAT_RUNTIME_SESSION_H
#define XPLAT_RUNTIME_SESSION_H
#include "xplat_link.h"

/* A port is exclusively owned by one application executor. Its static binding
 * provides one nonblocking read/write attempt, an output latch and a wrapping
 * millisecond clock. RT_LOST denotes a dropped or invalid received character.
 */
typedef struct rt_port rt_port;
typedef enum { RT_OK, RT_WAIT, RT_LOST, RT_END, RT_FAULT } rt_io;
rt_io rt_read(rt_port* port, uint8_t* octet);
rt_io rt_write(rt_port* port, uint8_t octet);
void rt_gpio_write(rt_port* port, int level);
uint32_t rt_now_ms(rt_port* port);

enum { RT_IDLE_MS = 100 };
typedef struct {
    xplat_link_rx parser;
    uint8_t* tx;
    size_t tx_capacity;
    size_t tx_pos, tx_left;
    uint32_t last_rx;
    uint8_t armed, level;
} rt_session;

/* Allocate distinct RX and TX storage for the entire session. No per-call
 * buffer is retained by a port. The TX capacity covers worst-case stuffing. */
int rt_session_init(rt_session* s, uint8_t* rx, size_t rx_size, uint8_t* tx,
                    size_t tx_size);

/* Task/main-loop context only. One owner drives this session at least once per
 * clock wrap. budget limits attempted UART octets; an accepted frame adds one
 * bounded encoding pass. WAIT means wait for RX (tx_left==0) or TX readiness.
 * OK means the budget was consumed. END/FAULT allow the executor to stop. */
rt_io rt_step(rt_session* s, rt_port* port, unsigned budget);
#endif
