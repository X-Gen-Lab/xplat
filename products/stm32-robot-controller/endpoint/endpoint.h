#ifndef ROBOT_ENDPOINT_H
#define ROBOT_ENDPOINT_H
#include "drive.h"
/** \brief Run the node indefinitely. A return indicates a scheduler failure. */
int endpoint_run(uint8_t node);
/** \brief Called on startup and periodically from the sole hardware owner. */
int node_open(void);
/** An observed latched fault with disabled output differs from failed I/O.
 * node_apply returns zero on success, NODE_INHIBITED or -1 on I/O failure. */
enum { NODE_INHIBITED = 1 };
int node_apply(const controller* state, uint16_t* current, bool reconnect);
/** Return zero only after asserting the software disable. */
int node_disable(void);
#endif
