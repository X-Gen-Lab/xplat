#ifndef ROBOT_ENDPOINT_H
#define ROBOT_ENDPOINT_H
#include "drive.h"
/** \brief Run the node indefinitely. A return indicates a scheduler failure. */
int endpoint_run(uint8_t node);
/** \brief Called on startup and periodically from the sole hardware owner. */
int node_open(void);
int node_apply(const controller* state, uint16_t* current, bool reconnect);
void node_disable(void);
#endif
