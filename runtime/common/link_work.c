#include "link_work.h"

int rt_link_work_init(rt_link_work* work, rt_buffer rx, rt_buffer tx,
                      unsigned budget) {
    if (!work || !budget ||
        !rt_session_init(&work->session, rx.data, rx.capacity, tx.data,
                         tx.capacity))
        return 0;
    work->budget = budget;
    return 1;
}

rt_interest rt_link_dispatch(void* context, rt_port* port) {
    rt_link_work* work = context;
    rt_io status = rt_step(&work->session, port, work->budget);
    if (status == RT_WAIT)
        return work->session.tx_left ? RT_WORK_WAIT_TX : RT_WORK_WAIT_RX;
    if (status == RT_END)
        return RT_WORK_DONE;
    return status == RT_OK ? RT_WORK_READY : RT_WORK_FAILED;
}
