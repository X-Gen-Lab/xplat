#ifndef XPLAT_RT_GPIO_H
#define XPLAT_RT_GPIO_H
#include "rt_status.h"

/** \file rt_gpio.h
 * \brief Set the logical activity output. Zero is inactive.
 * Task or main-loop context, synchronous, no allocation. The provider owns
 * the physical GPIO configuration or the retained Host latch.
 */
void rt_gpio_write(rt_port* port, int level);
#endif
