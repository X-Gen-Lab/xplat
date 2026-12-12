#include "gateway.h"
#include "rt_execution.h"
#include "rt_gpio.h"
#include "rt_stream.h"
#include "rt_time.h"

enum { IDLE_MS = 100, IO_BUDGET = 8 };

typedef struct {
    xplat_link_rx rx;
    uint8_t input[ROBOT_PAYLOAD], reply[ROBOT_MAX_WIRE];
    uint8_t outstanding[ROBOT_PAYLOAD];
    size_t position, length;
    uint32_t last_rx;
    robot_sample sample;
    bool armed, activity, pending;
} node_task;

static uint16_t word(const uint8_t* data) {
    return (uint16_t)((uint16_t)data[0] << 8) | data[1];
}

/* A board-side sampler supplies S/version, node, flags, boot and reading.
 * Bind node and boot on the first valid reading of this firmware session.
 * Each report gets a local sequence. Only the latest exact reply is an ACK. */
static size_t respond(node_task* task, size_t size) {
    const uint8_t* input = task->input;
    if (size == 8 && input[0] == 'S' && input[1] == 1) {
        robot_sample sample = {input[2], input[3], word(input + 4),
                               task->sample.sequence + 1, word(input + 6)};
        if (task->sample.node && (sample.node != task->sample.node ||
                                  sample.boot != task->sample.boot))
            return 0;
        if (!robot_payload(sample, task->outstanding))
            return 0;
        task->sample = sample;
        task->pending = true;
        return xplat_link_encode(task->outstanding, sizeof task->outstanding,
                                 task->reply, sizeof task->reply);
    }
    if (size == ROBOT_PAYLOAD && task->pending) {
        for (unsigned i = 0; i < ROBOT_PAYLOAD; ++i)
            if (task->outstanding[i] != input[i])
                return 0;
        static const uint8_t ack[] = {'A', 1};
        task->pending = false;
        return xplat_link_encode(ack, sizeof ack, task->reply,
                                 sizeof task->reply);
    }
    /* Diagnostic Link-v1 frames cannot be mistaken for sensor input. */
    if (size <= 3 && (!size || (input[0] != 'G' && input[0] != 'S')))
        return xplat_link_encode(input, size, task->reply, sizeof task->reply);
    return 0;
}

static void reset_rx(node_task* task) {
    xplat_link_init(&task->rx, task->input, sizeof task->input);
    task->armed = false;
}

static rt_interest dispatch(void* context, rt_port* port) {
    node_task* task = context;
    uint32_t now = rt_now_ms(port);
    if (task->armed && rt_elapsed(now, task->last_rx, IDLE_MS))
        reset_rx(task);
    for (unsigned i = 0; i < IO_BUDGET; ++i) {
        if (task->position < task->length) {
            rt_io result = rt_write(port, task->reply[task->position]);
            if (result == RT_WAIT)
                return RT_WORK_WAIT_TX;
            if (result != RT_OK)
                return RT_WORK_FAILED;
            ++task->position;
            continue;
        }
        uint8_t octet;
        rt_io result = rt_read(port, &octet);
        if (result == RT_WAIT)
            return RT_WORK_WAIT_RX;
        if (result == RT_LOST) {
            reset_rx(task);
            continue;
        }
        if (result != RT_OK)
            return RT_WORK_FAILED;
        task->last_rx = now;
        task->armed = true;
        size_t size = 0;
        if (xplat_link_feed(&task->rx, octet, &size) != XPLAT_LINK_FRAME)
            continue;
        task->position = 0;
        task->length = respond(task, size);
        if (task->length) {
            task->activity = !task->activity;
            rt_gpio_write(port, task->activity);
        }
    }
    return RT_WORK_READY;
}

int main(void) {
    static node_task task;
    reset_rx(&task);
    return rt_execute(dispatch, &task, IDLE_MS);
}
