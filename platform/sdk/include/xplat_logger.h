#ifndef XPLAT_LOGGER_H
#define XPLAT_LOGGER_H

#include <stddef.h>
#include <stdint.h>

/** \file xplat_logger.h
 * Caller-owned synchronous event logger. A build may set XPLAT_LOG_ENABLED
 * to 1. By default XPLAT_LOG expands to a void expression without evaluating
 * any arguments, referencing a sink or instantiating storage.
 */
#ifndef XPLAT_LOG_ENABLED
#define XPLAT_LOG_ENABLED 0
#endif
#if XPLAT_LOG_ENABLED != 0 && XPLAT_LOG_ENABLED != 1
#error "XPLAT_LOG_ENABLED must be either 0 or 1"
#endif

typedef enum {
    XPLAT_LOG_DEBUG,
    XPLAT_LOG_INFO,
    XPLAT_LOG_WARN,
    XPLAT_LOG_ERROR
} xplat_log_level;

/** \brief A sink consumes event and value by copy before returning.
 * The caller owns the sink and its context for the duration of use.
 * Interrupt safety, reentrancy and execution budget depend on the sink.
 */
typedef void (*xplat_log_sink)(void* context, xplat_log_level level,
                               uint16_t event, uint16_t value);

typedef struct {
    xplat_log_sink sink;
    void* context;
    xplat_log_level minimum;
} xplat_logger;

#if XPLAT_LOG_ENABLED
/** \brief Dispatch once when enabled and the level meets the threshold.
 * A NULL logger/sink or invalid severity produces no output. This function
 * never waits on its own; include the sink callback in the caller's deadline.
 */
static inline void xplat_log_emit(const xplat_logger* logger,
                                  xplat_log_level level, uint16_t event,
                                  uint16_t value) {
    if (logger && logger->sink &&
        (unsigned int)logger->minimum <= XPLAT_LOG_ERROR &&
        (unsigned int)level <= XPLAT_LOG_ERROR && level >= logger->minimum) {
        logger->sink(logger->context, level, event, value);
    }
}
#define XPLAT_LOG(logger, level, event, value)                                 \
    xplat_log_emit((logger), (level), (event), (value))
#else
#define XPLAT_LOG(logger, level, event, value) ((void)0)
#endif
#endif
