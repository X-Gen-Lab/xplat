#ifndef ROBOT_UPDATE_H
#define ROBOT_UPDATE_H

#include "esp_err.h"

/** \file update.h
 * \brief Consume a one-use local release approval after a healthy boot.
 * The owner calls once in app_main before UART dispatch. NVS is initialized,
 * the candidate partition is immutable through the call, and only the product
 * provisioning authority can modify the release record. Success schedules a
 * new slot at the next operator restart. A missing request is a no-op.
 */
esp_err_t robot_update_staged(void);

#endif
