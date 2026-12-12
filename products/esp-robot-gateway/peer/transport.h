#ifndef ROBOT_PEER_TRANSPORT_H
#define ROBOT_PEER_TRANSPORT_H
#include "gateway.h"

/** \brief Submit one sample to the local gateway. Success requires an exact
 * echo from the connected peer within 1 second. One socket per invocation.
 */
int robot_submit(uint16_t port, robot_sample sample);
#endif
