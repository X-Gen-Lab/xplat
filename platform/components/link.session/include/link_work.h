#ifndef XPLAT_LINK_WORK_H
#define XPLAT_LINK_WORK_H
#include "rt_execution.h"
#include "rt_memory.h"
#include "session.h"

/** \file link_work.h
 * A caller-owned instance of the Link echo service. Initialize once before
 * dispatching. RX and TX are non-overlapping, ordinary 8-bit data memory
 * valid for all calls. Multiple instances may use independent ports.
 */
typedef struct {
    rt_session session;
    unsigned budget;
} rt_link_work;

/** \brief Return zero for invalid buffers or a zero work budget. */
int rt_link_work_init(rt_link_work* work, rt_buffer rx, rt_buffer tx,
                      unsigned budget);
/** \brief Drive at most budget octets and select the next wait direction. */
rt_interest rt_link_dispatch(void* context, rt_port* port);
#endif
