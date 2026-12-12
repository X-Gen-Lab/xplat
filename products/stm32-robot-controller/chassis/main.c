#include "endpoint.h"
#include "xp_output.h"
int node_open(void) {
    return xp_output_open();
}
int node_apply(const controller* s, uint16_t* current, bool reconnect) {
    (void)reconnect;
    unsigned active = s->fsm.state == RUNNING;
    *current = (uint16_t)active;
    return xp_output_write(active);
}
void node_disable(void) {
    (void)xp_output_write(0);
}
int main(void) {
    return endpoint_run(CHASSIS);
}
