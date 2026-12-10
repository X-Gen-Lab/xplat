#include "rt_execution.h"
#include "rt_stream.h"
#include "rt_time.h"
#include "xp_transfer.h"

/* A complete four-octet record is echoed. Its 250 ms deadline begins at
 * the first octet. The idle receiver may wait indefinitely for that octet. */
typedef enum { AWAIT_RECORD, READ_REST, WRITE_RECORD } record_phase;
typedef struct {
    xp_transfer_t transfer;
    uint8_t bytes[4];
    record_phase phase;
} record_echo;

static rt_interest work(void* context, rt_port* port) {
    record_echo* echo = context;
    uint32_t now = rt_now_ms(port);
    xp_transfer_result_t result;
    if (echo->phase == AWAIT_RECORD) {
        switch (rt_read(port, echo->bytes)) {
            case RT_OK:
                xp_transfer_read(&echo->transfer, echo->bytes + 1,
                                 sizeof echo->bytes - 1u, now, 250);
                echo->phase = READ_REST;
                return RT_WORK_READY;
            case RT_WAIT:
                return RT_WORK_WAIT_RX;
            case RT_END:
                return RT_WORK_DONE;
            default:
                return RT_WORK_FAILED;
        }
    }
    result = xp_transfer_step(&echo->transfer, port, now, 2);
    switch (result) {
        case XP_TRANSFER_DONE:
            if (echo->phase == READ_REST) {
                xp_transfer_write(&echo->transfer, echo->bytes,
                                  sizeof echo->bytes, now, 250);
                echo->phase = WRITE_RECORD;
            } else {
                echo->phase = AWAIT_RECORD;
            }
            return RT_WORK_READY;
        case XP_TRANSFER_TIMEOUT:
            if (echo->phase == READ_REST) {
                echo->phase = AWAIT_RECORD;
                return RT_WORK_READY;
            }
            return RT_WORK_FAILED;
        case XP_TRANSFER_WAIT:
            return echo->phase == WRITE_RECORD ? RT_WORK_WAIT_TX
                                               : RT_WORK_WAIT_RX;
        case XP_TRANSFER_READY:
            return RT_WORK_READY;
        default:
            return RT_WORK_FAILED;
    }
}

int main(void) {
    static record_echo echo;
    return rt_execute(work, &echo, 5);
}
