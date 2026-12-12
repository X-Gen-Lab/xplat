#ifndef XP_IDF_OTA_H
#define XP_IDF_OTA_H

#include "esp_ota_ops.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** \file xp_idf_ota.h
 * One exclusive updater task owns the inactive slot, its flash access and
 * this zero-initialized context through activation or cancellation. Every
 * operation is synchronous and may block for native flash I/O. No ISR use.
 * Treat fields as private. Never move or copy a live context. The exclusive
 * updater must serialize calls. Cancellation is allowed between chunks.
 */
typedef enum {
    XP_IDF_OTA_IDLE,
    XP_IDF_OTA_TRANSFER,
    XP_IDF_OTA_VERIFIED,
    XP_IDF_OTA_ACTIVATED,
    XP_IDF_OTA_FAILED,
    XP_IDF_OTA_CANCELLING
} xp_idf_ota_phase;

typedef struct {
    xp_idf_ota_phase phase;
    const esp_partition_t* slot;
    esp_ota_handle_t handle;
    size_t size;
    size_t written;
    uint8_t digest[32];
} xp_idf_ota;

/** \brief Begin a complete image transfer. Copy the authorized manifest's
 * SHA-256 of all image bytes, including the signing sector when present.
 * IDF owns signature validation. This digest alone does not authenticate a
 * sender. Reject pending trials, missing rollback, or a scheduled switch.
 */
esp_err_t xp_idf_ota_prepare(xp_idf_ota* job, size_t size,
                             const uint8_t sha256[32]);
/** \brief Append a borrowed nonempty RAM span. Abort on failure or overrun. */
esp_err_t xp_idf_ota_write(xp_idf_ota* job, const void* data, size_t size);
/** \brief Finish native validation and check the exact on-flash bytes. */
esp_err_t xp_idf_ota_verify(xp_idf_ota* job);
/** \brief Recheck the image and schedule the next boot. Caller reboots. */
esp_err_t xp_idf_ota_activate(xp_idf_ota* job);
/** \brief Discard a transfer or validation without changing the boot slot.
 * After any prepare/write/verify error call cancel before discarding the
 * context. A failed release retains the handle for cancellation retry only.
 * Reuse the context after successful cancellation.
 */
esp_err_t xp_idf_ota_cancel(xp_idf_ota* job);
/** \brief After startup self-tests, confirm a pending trial or request
 * rollback and reboot. Stable/factory boots are unchanged. Propagate any
 * failure to roll back to the caller for entry into its safe state.
 */
esp_err_t xp_idf_ota_resolve_trial(bool healthy);

#ifdef __cplusplus
}
#endif
#endif
