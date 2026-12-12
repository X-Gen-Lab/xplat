#include "xp_staging.h"
#include "xplat_cube.h"
#include <xplat_staging.h>

/* This adapter admits only a bank-one image and non-swapped bank-two
 * storage. The source SDK generated both windows from the linker layout. */
enum { BANK_BYTES = 256u * 1024u };
static unsigned failed;

uint32_t xp_staging_capacity(void) {
    const uintptr_t base = FLASH_BASE;
    const uintptr_t boundary = base + BANK_BYTES;
    const uintptr_t end = boundary + BANK_BYTES;
    if (failed || !xp_cube_poll_ready() || SCB->VTOR != XPLAT_ACTIVE_BASE ||
        XPLAT_ACTIVE_BASE < base || XPLAT_ACTIVE_BASE >= boundary ||
        XPLAT_ACTIVE_BYTES == 0 ||
        XPLAT_ACTIVE_BYTES > boundary - XPLAT_ACTIVE_BASE ||
        XPLAT_STAGING_BASE < boundary || XPLAT_STAGING_BASE >= end ||
        !XPLAT_STAGING_BYTES ||
        XPLAT_STAGING_BYTES > end - XPLAT_STAGING_BASE ||
        (XPLAT_STAGING_BASE - boundary) % FLASH_PAGE_SIZE ||
        XPLAT_STAGING_BYTES % FLASH_PAGE_SIZE ||
        !(FLASH->OPTR & FLASH_OPTR_DBANK) ||
        *(const volatile uint16_t*)FLASH_SIZE_DATA_REGISTER != 512 ||
        (FLASH->SR & FLASH_SR_BSY) || !(FLASH->CR & FLASH_CR_LOCK))
        return 0;
    __HAL_RCC_SYSCFG_CLK_ENABLE();
    if (SYSCFG->MEMRMP & SYSCFG_MEMRMP_FB_MODE)
        return 0;
    return XPLAT_STAGING_BYTES;
}

static int in_range(uint32_t offset, uint32_t size) {
    uint32_t capacity = xp_staging_capacity();
    return capacity >= size && offset <= capacity - size && offset % size == 0;
}

static uint64_t load(uint32_t offset) {
    return *(const volatile uint64_t*)((uintptr_t)XPLAT_STAGING_BASE + offset);
}

int xp_staging_read(uint32_t offset, uint64_t* value) {
    if (!value || !in_range(offset, sizeof(*value)))
        return -1;
    *value = load(offset);
    return 0;
}

static int relock(HAL_StatusTypeDef operation) {
    if (HAL_FLASH_Lock() != HAL_OK || !(FLASH->CR & FLASH_CR_LOCK) ||
        operation != HAL_OK) {
        failed = 1;
        return -2;
    }
    return 0;
}

int xp_staging_erase(uint32_t offset) {
    if (!in_range(offset, FLASH_PAGE_SIZE))
        return -1;
    FLASH_EraseInitTypeDef erase = {0};
    erase.TypeErase = FLASH_TYPEERASE_PAGES;
    erase.Banks = FLASH_BANK_2;
    erase.Page = (XPLAT_STAGING_BASE - FLASH_BASE - BANK_BYTES + offset) /
                 FLASH_PAGE_SIZE;
    erase.NbPages = 1;
    uint32_t bad_page = 0;
    HAL_StatusTypeDef status = HAL_FLASH_Unlock();
    if (status == HAL_OK)
        status = HAL_FLASHEx_Erase(&erase, &bad_page);
    if (relock(status))
        return -2;
    if (bad_page != UINT32_MAX)
        failed = 1;
    for (uint32_t n = 0; n < FLASH_PAGE_SIZE; n += sizeof(uint64_t))
        if (load(offset + n) != UINT64_MAX)
            failed = 1;
    return failed ? -2 : 0;
}

int xp_staging_program(uint32_t offset, uint64_t value) {
    if (value == UINT64_MAX || !in_range(offset, sizeof(value)) ||
        load(offset) != UINT64_MAX)
        return -1;
    HAL_StatusTypeDef status = HAL_FLASH_Unlock();
    if (status == HAL_OK)
        status = HAL_FLASH_Program(FLASH_TYPEPROGRAM_DOUBLEWORD,
                                   XPLAT_STAGING_BASE + offset, value);
    if (relock(status))
        return -2;
    if (load(offset) != value)
        failed = 1;
    return failed ? -2 : 0;
}
