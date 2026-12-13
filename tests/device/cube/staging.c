#include "xp_staging.h"
#include <assert.h>
#include <stddef.h>
#include <xplat_cube.h>

uint64_t banks[65536];
uintptr_t start, storage;
unsigned bytes = 4096, running = 1;
uint16_t kib = 512;
registers regs;

static unsigned unlocks, locks, erases, writes;
static char fault;

int xp_cube_poll_ready(void) {
    return running;
}
HAL_StatusTypeDef HAL_FLASH_Unlock(void) {
    ++unlocks;
    if (fault == 'u')
        return HAL_ERROR;
    regs.CR = 0;
    return HAL_OK;
}
HAL_StatusTypeDef HAL_FLASH_Lock(void) {
    ++locks;
    if (fault == 'l')
        return HAL_ERROR;
    regs.CR = FLASH_CR_LOCK;
    return HAL_OK;
}
HAL_StatusTypeDef HAL_FLASHEx_Erase(FLASH_EraseInitTypeDef* p, uint32_t* bad) {
    assert(!regs.CR && p->Banks == FLASH_BANK_2 && p->NbPages == 1 &&
           p->Page == 127 && p->TypeErase == FLASH_TYPEERASE_PAGES);
    ++erases;
    *bad = UINT32_MAX;
    if (fault == 'e')
        return HAL_ERROR;
    for (unsigned i = 65280; i < 65536; ++i)
        banks[i] = UINT64_MAX;
    if (fault == 'd')
        banks[65535] = 1;
    return HAL_OK;
}
HAL_StatusTypeDef HAL_FLASH_Program(unsigned mode, uintptr_t address,
                                    uint64_t data) {
    assert(!regs.CR && mode == FLASH_TYPEPROGRAM_DOUBLEWORD);
    assert(address == (uintptr_t)&banks[65535]);
    ++writes;
    if (fault == 'p')
        return HAL_ERROR;
    banks[65535] = data ^ (uint64_t)(fault == 'v');
    return HAL_OK;
}

int main(int argc, char** argv) {
    assert(argc == 2);
    start = regs.VTOR = FLASH_BASE;
    storage = (uintptr_t)&banks[65024];
    regs.OPTR = FLASH_OPTR_DBANK;
    regs.CR = FLASH_CR_LOCK;
    assert(xp_staging_capacity() == 4096);
    kib = 256;
    assert(!xp_staging_capacity());
    kib = 512;
    regs.OPTR = 0;
    assert(!xp_staging_capacity());
    regs.OPTR = FLASH_OPTR_DBANK;
    regs.MEMRMP = SYSCFG_MEMRMP_FB_MODE;
    assert(!xp_staging_capacity());
    regs.MEMRMP = 0;
    regs.SR = FLASH_SR_BSY;
    assert(!xp_staging_capacity());
    regs.SR = 0;
    regs.CR = 0;
    assert(!xp_staging_capacity());
    regs.CR = FLASH_CR_LOCK;
    regs.VTOR++;
    assert(!xp_staging_capacity());
    regs.VTOR--;
    running = 0;
    assert(!xp_staging_capacity());
    running = 1;
    bytes += 2048;
    assert(!xp_staging_capacity());
    bytes -= 2048;
    storage = FLASH_BASE;
    assert(!xp_staging_capacity());
    storage = (uintptr_t)&banks[65023];
    assert(!xp_staging_capacity());
    storage = (uintptr_t)&banks[65024];
    uint64_t value = 7;
    assert(xp_staging_read(4096, &value) == -1 && value == 7);
    assert(xp_staging_read(0, NULL) == -1);
    assert(xp_staging_program(1, 1) == -1);
    assert(xp_staging_program(UINT32_MAX - 7, 1) == -1);
    assert(xp_staging_program(4088, 1) == -1);
    assert(xp_staging_erase(1) == -1);
    assert(xp_staging_erase(4096) == -1);
    assert(!unlocks && !locks && !erases && !writes);
    fault = argv[1][0];
    int erase = xp_staging_erase(2048);
    assert(unlocks == 1 && locks == 1 && !banks[65279] && !banks[0]);
    if (fault == 'u' || fault == 'l' || fault == 'e' || fault == 'd') {
        assert(erase == -2 && !xp_staging_capacity());
        assert(xp_staging_erase(2048) == -1 && unlocks == 1);
        return 0;
    }
    assert(!erase && erases == 1 && regs.CR == FLASH_CR_LOCK);
    assert(xp_staging_program(4088, UINT64_MAX) == -1);
    int program = xp_staging_program(4088, UINT64_C(0x123456789));
    assert(unlocks == 2 && locks == 2 && writes == 1 &&
           regs.CR == FLASH_CR_LOCK);
    if (fault == 'p' || fault == 'v') {
        assert(program == -2 && !xp_staging_capacity());
        assert(xp_staging_program(4088, 1) == -1 && unlocks == 2);
        return 0;
    }
    assert(!program && !xp_staging_read(4088, &value));
    assert(value == UINT64_C(0x123456789));
    assert(xp_staging_program(4088, 2) == -1 && unlocks == 2);
    return 0;
}
