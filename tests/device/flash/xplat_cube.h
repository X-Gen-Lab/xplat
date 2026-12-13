#ifndef XPLAT_TEST_FLASH_HAL_H
#define XPLAT_TEST_FLASH_HAL_H
#include <stdint.h>
/* Unit boundary for register state and an in-memory bank. No MMIO. */
extern uint64_t banks[65536];
extern uintptr_t start, storage;
extern unsigned bytes, running;
extern uint16_t kib;
typedef enum { HAL_OK, HAL_ERROR } HAL_StatusTypeDef;
typedef struct {
    uint32_t TypeErase, Banks, Page, NbPages;
} FLASH_EraseInitTypeDef;
typedef struct {
    uintptr_t VTOR;
    unsigned OPTR, SR, CR, MEMRMP;
} registers;
extern registers regs;
#define FLASH                         (&regs)
#define SCB                           (&regs)
#define SYSCFG                        (&regs)
#define FLASH_BASE                    ((uintptr_t)banks)
#define FLASH_SIZE_DATA_REGISTER      (&kib)
#define FLASH_PAGE_SIZE               2048u
#define FLASH_OPTR_DBANK              4
#define FLASH_SR_BSY                  1
#define FLASH_CR_LOCK                 8
#define SYSCFG_MEMRMP_FB_MODE         2
#define __HAL_RCC_SYSCFG_CLK_ENABLE() ((void)0)
#define FLASH_TYPEERASE_PAGES         12
#define FLASH_BANK_2                  2
#define FLASH_TYPEPROGRAM_DOUBLEWORD  7
int xp_cube_poll_ready(void);
HAL_StatusTypeDef HAL_FLASH_Unlock(void);
HAL_StatusTypeDef HAL_FLASH_Lock(void);
HAL_StatusTypeDef HAL_FLASHEx_Erase(FLASH_EraseInitTypeDef* p, uint32_t* bad);
HAL_StatusTypeDef HAL_FLASH_Program(unsigned mode, uintptr_t address,
                                    uint64_t data);
#endif
