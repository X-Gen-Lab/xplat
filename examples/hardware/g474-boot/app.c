#include "uff/app.h"
#include "board_config.h"
#include "reference.h"
#include "stm32_port.h"
#include "uff/protocol.h"

static volatile uff_mailbox_t mailbox __attribute__((section(".uff_mailbox")));
static uff_engine_t engine;
extern const uint8_t uff_vectors[];

void uff_firmware_main(void) {
    if (uff_stm32_open() != UFF_OK || mailbox.magic != UFF_MAIL_MAGIC ||
        mailbox.target.image.link_address != (uintptr_t)uff_vectors ||
        *(volatile const uint32_t*)0xe000ed08u != (uintptr_t)uff_vectors ||
        uff_engine_open(&engine, &uff_board_engine) != UFF_OK) {
        return;
    }
    /* Both images require a functioning protocol CRC before accepting the
     * handoff. */
    static const uint8_t vector[] = {0x55, 0x46, 0x46, 0x31, 4,    0,   3,
                                     0,    0x44, 0x33, 0x22, 0x11, 'a', 'b',
                                     'c',  0x64, 0x6e, 0x6d, 0x63};
    uff_frame_t frame;
    if (uff_frame_decode(vector, sizeof(vector), &frame) != UFF_OK ||
        frame.request_id != 0x11223344u || frame.body_size != 3u) {
        return;
    }
    uff_boot_target_t running = mailbox.target;
    if (running.trial &&
        uff_app_confirm_running(&engine, &running, true) != UFF_OK) {
        return;
    }
    mailbox.magic = 0;
    uff_stm32_uart_open();
#ifdef G474_RECOVERY_APP
    static const uint8_t banner[] =
        "G474 development recovery image confirmed\r\n";
#else
    static const uint8_t banner[] =
        "G474 development application confirmed\r\n";
#endif
    (void)uff_stm32_uart_send(banner, sizeof(banner) - 1);
    for (;;) {
        uff_stm32_watchdog_feed();
    }
}
