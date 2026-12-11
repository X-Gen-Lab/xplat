#include "uff/app.h"
/** \file Exercise the generated G474 board policy and unmodified UFF engine
 * on a Host NOR model. Each injected cut keeps completed doublewords, discards
 * the volatile engine and reopens the dual-page journal. */
#include "board_config.h"
#include "stm32_port.h"
#include "uff/protocol.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            fprintf(stderr, "model:%d failed: %s\n", __LINE__, #expr);         \
            exit(1);                                                           \
        }                                                                      \
    } while (0)
#define EXPECT(call, wanted)                                                   \
    do {                                                                       \
        uff_status_t actual_ = (call);                                         \
        if (actual_ != (wanted)) {                                             \
            fprintf(stderr, "model:%d %s returned %d; expected %d\n",          \
                    __LINE__, #call, actual_, (int)(wanted));                  \
            exit(1);                                                           \
        }                                                                      \
    } while (0)

enum { PAGE = 2048, UNIT = 8 };
typedef struct {
    uint8_t bytes[UFF_BOARD_FLASH_SIZE];
    /* G4 ECC units require an erase before reprogramming even all-ones data. */
    uint8_t used[UFF_BOARD_FLASH_SIZE / UNIT];
} medium_t;
static medium_t nor, trial_snapshot;
static uff_engine_t engine;
static const uff_partition_t* fault_area;
static unsigned units_before_cut;
static size_t writes;

static bool inside(uint64_t position, uint64_t count) {
    return position <= sizeof(nor.bytes) &&
           count <= sizeof(nor.bytes) - position;
}
static uff_status_t nor_read(void* unused, uint64_t off, void* dst, size_t n) {
    (void)unused;
    if (!inside(off, n))
        return UFF_ERR_RANGE;
    memcpy(dst, nor.bytes + off, n);
    return UFF_OK;
}
static uff_status_t nor_program(void* unused, uint64_t off, const void* data,
                                size_t n) {
    const uint8_t* src = data;
    (void)unused;
    if (!inside(off, n) || !uff_stm32_write_allowed(off, n, false))
        return UFF_ERR_ACCESS;
    if (off % UNIT || n % UNIT)
        return UFF_ERR_ALIGNMENT;
    for (size_t i = 0; i < n; i += UNIT) {
        const uint64_t at = off + i;
        if (fault_area && at >= fault_area->offset &&
            at - fault_area->offset < fault_area->size) {
            if (!units_before_cut) {
                fault_area = NULL;
                return UFF_ERR_IO;
            }
            --units_before_cut;
        }
        if (nor.used[at / UNIT])
            return UFF_ERR_PROGRAM;
        nor.used[at / UNIT] = 1;
        memcpy(nor.bytes + at, src + i, UNIT);
        ++writes;
    }
    return UFF_OK;
}
static uff_status_t nor_erase(void* unused, uint64_t off, uint64_t n) {
    (void)unused;
    if (!inside(off, n) || !uff_stm32_write_allowed(off, n, true))
        return UFF_ERR_ACCESS;
    if (off % PAGE || n % PAGE)
        return UFF_ERR_ALIGNMENT;
    memset(nor.bytes + off, 0xff, n);
    memset(nor.used + off / UNIT, 0, n / UNIT);
    ++writes;
    return UFF_OK;
}
static uff_status_t nor_sync(void* unused) {
    (void)unused;
    return UFF_OK;
}
static uff_status_t nor_sector(void* unused, uint64_t off,
                               uff_sector_t* sector) {
    (void)unused;
    if (off >= sizeof(nor.bytes))
        return UFF_ERR_RANGE;
    sector->offset = off - off % PAGE;
    sector->size = PAGE;
    return UFF_OK;
}
const uff_storage_ops_t uff_stm32_flash_ops = {nor_read, nor_program, nor_erase,
                                               nor_sync, nor_sector};

typedef struct {
    uint8_t* data;
    size_t size;
} blob_t;
static blob_t load_image(const char* path) {
    FILE* stream = fopen(path, "rb");
    CHECK(stream && fseek(stream, 0, SEEK_END) == 0);
    long size = ftell(stream);
    CHECK(size >= (long)UFF_BOARD_ENVELOPE &&
          (unsigned long)size <= uff_board_primary.size);
    blob_t image = {malloc((size_t)size), (size_t)size};
    CHECK(image.data && fseek(stream, 0, SEEK_SET) == 0);
    CHECK(fread(image.data, 1, image.size, stream) == image.size &&
          fclose(stream) == 0);
    return image;
}
static void reopen(void) {
    memset(&engine, 0, sizeof engine);
    EXPECT(uff_engine_open(&engine, &uff_board_engine), UFF_OK);
}
static void settle(void) {
    for (unsigned i = 0; i < UFF_BOARD_FLASH_SIZE / PAGE + 4; ++i) {
        uff_status_t r = uff_engine_step(&engine);
        if (r == UFF_OK)
            return;
        CHECK(r == UFF_ERR_AGAIN);
    }
    CHECK(0 && "install failed to converge");
}
static void begin(const blob_t* image, uint64_t id) {
    EXPECT(uff_update_begin(&engine, id, image->data, UFF_BOARD_ENVELOPE),
           UFF_OK);
}
static void transmit(const blob_t* image, uint64_t id, size_t start,
                     size_t limit) {
    while (start < limit) {
        size_t n = limit - start;
        if (n > 299)
            n = 299;
        EXPECT(uff_update_write(&engine, id, start, image->data + start, n),
               UFF_OK);
        start += n;
    }
}
static void check_boot(uint32_t counter, bool trial,
                       uff_boot_target_t* target) {
    EXPECT(uff_boot_select(&engine, target), UFF_OK);
    CHECK(target->slot == UFF_SLOT_PRIMARY && target->trial == trial);
    CHECK(target->image.security_counter == counter);
}
static void factory(const blob_t* old) {
    memset(nor.bytes, 0xff, sizeof nor.bytes);
    memcpy(nor.bytes + uff_board_primary.offset, old->data, old->size);
    memset(nor.used + uff_board_primary.offset / UNIT, 1,
           (old->size + UNIT - 1) / UNIT);
    reopen();
    EXPECT(uff_boot_enroll_factory(&engine, 1), UFF_OK);
    uff_boot_target_t boot;
    check_boot(5, true, &boot);
    EXPECT(uff_boot_confirm(&engine, &boot), UFF_OK);
    reopen();
    check_boot(5, false, &boot);
}
static bool maintenance(void* granted, uff_command_t command, uint64_t id) {
    (void)command;
    (void)id;
    return *(const bool*)granted;
}
static void service_command(bool grant, uint64_t id, const blob_t* candidate,
                            uff_status_t expected) {
    uff_service_t service;
    EXPECT(uff_service_init(&service, &engine, maintenance, &grant), UFF_OK);
    uint8_t body[8 + UFF_BOARD_ENVELOPE], reply[UFF_SERVICE_REPLY_MAX];
    for (size_t i = 0; i < sizeof body; ++i)
        body[i] = (uint8_t)(id >> (8 * i));
    size_t n = 8;
    uint8_t command = UFF_CMD_ABORT;
    if (candidate) {
        command = UFF_CMD_BEGIN;
        memcpy(body + 8, candidate->data, UFF_BOARD_ENVELOPE);
        n = sizeof body;
    }
    uff_frame_t request = {command, 7, body, n};
    size_t written = 0;
    bool reset = true;
    EXPECT(uff_service_dispatch(&service, &request, reply, sizeof reply,
                                &written, &reset),
           UFF_OK);
    uff_frame_t response;
    EXPECT(uff_frame_decode(reply, written, &response), UFF_OK);
    CHECK(!reset && response.command == (command | UFF_WIRE_RESPONSE) &&
          response.request_id == 7 && response.body_size == 4);
    for (size_t i = 0; i < 4; ++i)
        CHECK(response.body[i] == (uint8_t)((uint32_t)expected >> (8 * i)));
}
static void reject_image(const char* file, uff_status_t expected) {
    blob_t wrong = load_image(file);
    size_t before = writes;
    EXPECT(uff_update_begin(&engine, 2, wrong.data, UFF_BOARD_ENVELOPE),
           expected);
    CHECK(writes == before);
    free(wrong.data);
}
static void reject_vector(const char* path) {
    blob_t bad = load_image(path);
    begin(&bad, 2);
    transmit(&bad, 2, 0, bad.size);
    EXPECT(uff_update_end(&engine, 2), UFF_ERR_FORMAT);
    uff_boot_target_t boot;
    check_boot(5, false, &boot);
    size_t before = writes;
    service_command(false, 2, NULL, UFF_ERR_ACCESS);
    CHECK(writes == before && engine.status.phase == UFF_PHASE_DOWNLOADING);
    service_command(true, 2, NULL, UFF_OK);
    free(bad.data);
}
static void install(const blob_t* next) {
    const uint64_t id = 3;
    size_t split = next->size / 2;
    begin(next, id);
    transmit(next, id, 0, split);
    size_t durable = (size_t)engine.status.durable_offset;
    CHECK(durable <= split && durable < next->size);
    reopen();
    CHECK(engine.status.received_offset == durable &&
          engine.status.transaction_id == id);
    transmit(next, id, durable, next->size);
    EXPECT(uff_update_end(&engine, id), UFF_OK);
    uff_boot_target_t boot;
    check_boot(5, false, &boot);
    EXPECT(uff_update_activate(&engine, id), UFF_OK);
    fault_area = &uff_board_primary;
    units_before_cut = 3;
    EXPECT(uff_engine_step(&engine), UFF_ERR_IO);
    CHECK(!fault_area && nor.used[uff_board_primary.offset / UNIT] &&
          !nor.used[uff_board_primary.offset / UNIT + 3]);
    reopen();
    CHECK(engine.status.phase == UFF_PHASE_INSTALLING);
    settle();
    CHECK(engine.status.phase == UFF_PHASE_TRIAL);
    CHECK(
        !memcmp(nor.bytes + uff_board_primary.offset, next->data, next->size));
    printf("PASS receive restart at %zu/%zu; interrupted primary copy after 24 "
           "bytes; authenticated copy resumed\n",
           durable, split);
}
static void test_trials(void) {
    uff_boot_target_t boot;
    trial_snapshot = nor;
    check_boot(6, true, &boot);
    reopen();
    CHECK(engine.status.attempts == 1);
    EXPECT(uff_boot_confirm(&engine, &boot), UFF_OK);
    reopen();
    CHECK(engine.status.security_floor == 6);
    check_boot(6, false, &boot);
    puts("PASS durable trial debit, explicit confirmation and floor=6");
    nor = trial_snapshot;
    for (unsigned i = 0; i < uff_board_engine.max_attempts; ++i) {
        reopen();
        check_boot(6, true, &boot);
        CHECK(engine.status.attempts == i + 1);
    }
    reopen();
    EXPECT(uff_boot_select(&engine, &boot), UFF_ERR_AGAIN);
    settle();
    reopen();
    CHECK(engine.status.phase == UFF_PHASE_RECOVERY &&
          uff_boot_select(&engine, &boot) != UFF_OK);
    EXPECT(uff_boot_request_rollback(&engine), UFF_ERR_UNSUPPORTED);
    puts("PASS trial exhaustion -> recovery; COPY has no previous primary to "
         "restore");
}
int main(int argc, char** argv) {
    CHECK(argc == 9 && UFF_BOARD_PROGRAM_UNIT == UNIT &&
          uff_board_engine.max_attempts == 2);
    blob_t old = load_image(argv[1]), next = load_image(argv[2]);
    factory(&old);
    CHECK(uff_board_state0.offset != uff_board_state1.offset &&
          uff_board_state0.size == PAGE && uff_board_state1.size == PAGE);
    CHECK(!uff_stm32_write_allowed(0, PAGE, true) &&
          !uff_stm32_write_allowed(uff_board_reserved.offset, UNIT, false));
    reject_image(argv[3], UFF_ERR_COMPAT);
    reject_image(argv[4], UFF_ERR_AUTH);
    reject_image(argv[5], UFF_ERR_ROLLBACK);
    reject_image(argv[8], UFF_ERR_CAPACITY);
    reject_vector(argv[6]);
    puts("PASS wrong board/key/floor, signed invalid vectors, unauthorized "
         "service; factory image preserved");
    install(&next);
    test_trials();
    blob_t rescue = load_image(argv[7]);
    size_t before = writes;
    service_command(false, 4, &rescue, UFF_ERR_ACCESS);
    CHECK(writes == before && engine.status.phase == UFF_PHASE_RECOVERY);
    service_command(true, 4, &rescue, UFF_OK);
    transmit(&rescue, 4, 0, rescue.size);
    EXPECT(uff_update_end(&engine, 4), UFF_OK);
    EXPECT(uff_update_activate(&engine, 4), UFF_OK);
    settle();
    uff_boot_target_t recovered;
    check_boot(7, true, &recovered);
    EXPECT(uff_app_confirm_running(&engine, &recovered, true), UFF_OK);
    reopen();
    check_boot(7, false, &recovered);
    puts("PASS oversized signed length rejected; unauthorized recovery BEGIN "
         "denied; "
         "authorized signed recovery installed, confirmed, floor=7");
    free(rescue.data);
    free(next.data);
    free(old.data);
    return 0;
}
