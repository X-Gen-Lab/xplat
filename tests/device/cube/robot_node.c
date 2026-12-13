/* Compile this translation unit once for each actual firmware entry.
 * Each image has its own static storage, including its warm boot serial. */
#include <assert.h>
#include <string.h>
#define CONCAT_INNER(a, b) a##b
#define CONCAT(a, b)       CONCAT_INNER(a, b)
#define LOCAL(name)        CONCAT(IMAGE, name)
#define main               LOCAL(_start)
#define node_open          LOCAL(_open)
#define node_disable       LOCAL(_disable)
#define node_apply         LOCAL(_apply)
#define node_observation   LOCAL(_observation)
#define node_heartbeat     LOCAL(_heartbeat)
#define node_cycles        LOCAL(_cycles)
#define endpoint_run       LOCAL(_run)
#define available_staging  LOCAL(_staging)

#include "endpoint/endpoint.c"
#ifdef AXIS
#include "motor/motor.c"
#else
#include "endpoint/output.c"
#endif
#include ENTRY

const controller* LOCAL(_reset)(void) {
    /* Restore ordinary zero-initialized storage. Preserve .noinit only. */
    memset(&bus, 0, sizeof bus);
    node_cycles = node_observation = node_heartbeat = 0;
#ifdef AXIS
    opened = running = false;
#endif
    assert(main() == -1); /* scheduler captured by the simulation */
    return &bus.control;
}
