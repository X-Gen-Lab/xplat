#ifndef XPLAT_RT_STATUS_H
#define XPLAT_RT_STATUS_H

/** \file rt_status.h
 * A port instance is owned by one execution context. Its representation
 * belongs to the selected provider. Separate instances carry separate state.
 */
typedef struct rt_port rt_port;

/** Result of a single nonblocking operation. WAIT permits retry, LOST means
 * the receive stream lost a character, END denotes orderly end of input,
 * and FAULT is terminal. Only OK transfers a character.
 */
typedef enum { RT_OK, RT_WAIT, RT_LOST, RT_END, RT_FAULT } rt_io;
#endif
