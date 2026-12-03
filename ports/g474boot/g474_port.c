/* STM32G474RE, 512 KiB dual-bank NOR, privileged single-owner HSI16 boot.
 * Register definitions follow ST's STM32G474xx CMSIS device header v1.2.4.
 * Physical power-cut behavior and option bytes are qualified per board. */
#include "board_config.h"
#include "stm32_port.h"

#define REG(address)   (*(volatile uint32_t*)(uintptr_t)(address))
#define BIT(n)         (UINT32_C(1) << (n))
#define RCC            UINT32_C(0x40021000)
#define GPIOA          UINT32_C(0x48000000)
#define GPIOC          UINT32_C(0x48000800)
#define FLASH          UINT32_C(0x40022000)
#define UART           UINT32_C(0x40004400)
#define IWDG           UINT32_C(0x40003000)
#define SYSTICK        UINT32_C(0xe000e010)
#define ACR            REG(FLASH)
#define KEYR           REG(FLASH + 0x08u)
#define SR             REG(FLASH + 0x10u)
#define CR             REG(FLASH + 0x14u)
#define OPTR           REG(FLASH + 0x20u)
#define BANK_MODE      REG(0x40010000u)
#define CACHE_ENABLE   (BIT(8) | BIT(9) | BIT(10))
#define CACHE_RESET    (BIT(11) | BIT(12))
#define FLASH_ERRORS   (BIT(1) | (UINT32_C(0x7f) << 3u) | BIT(14) | BIT(15))
#define FLASH_BUSY     BIT(16)
#define FLASH_LOCK     BIT(31)
#define FLASH_CLEAR    (FLASH_ERRORS | BIT(0))
#define PAGE_SIZE      2048u
#define BANK_SIZE      (256u * 1024u)
#define APP_START      UINT32_C(0x10000)
#define RESERVED_START UINT32_C(0x79000)
#define RAMFUNC        __attribute__((section(".ramfunc"), noinline))
_Static_assert(
    UFF_BOARD_FLASH_BASE == 0x08000000u &&
        UFF_BOARD_FLASH_SIZE == 2u * BANK_SIZE &&
        UFF_BOARD_PROGRAM_UNIT == 8u && UFF_BOARD_HSI == 16000000u,
    "this controller port requires the registered G474RE dual-bank profile");

static bool opened;

static bool dual_bank_origin(void) {
    return (OPTR & (BIT(22) | BIT(20))) == BIT(22) && !(BANK_MODE & BIT(8));
}

static RAMFUNC void disable_flash_cache(void) {
    ACR &= ~CACHE_ENABLE;
    __asm__ volatile("dsb\nisb" ::: "memory");
    ACR |= CACHE_RESET;
    ACR &= ~CACHE_RESET;
    __asm__ volatile("dsb\nisb" ::: "memory");
}

uff_status_t uff_stm32_open(void) {
    uint32_t ipsr, control;
    opened = false;
    __asm__ volatile("mrs %0, ipsr" : "=r"(ipsr));
    __asm__ volatile("mrs %0, control" : "=r"(control));
    if (ipsr || (control & 3u) ||
        ((REG(0xe000ed00u) >> 4u) & 0xfffu) != 0xc24u ||
        (REG(0xe0042000u) & 0xfffu) != 0x469u ||
        *(volatile const uint16_t*)(uintptr_t)0x1fff75e0u != 512u) {
        return UFF_ERR_COMPAT;
    }
    /* HSI16 selected and stable; AHB, APB1 and APB2 prescalers all one. */
    if ((REG(RCC) & (BIT(8) | BIT(10))) != (BIT(8) | BIT(10)) ||
        (REG(RCC + 0x08u) & UINT32_C(0x3fff)) != 0x5u) {
        return UFF_ERR_STATE;
    }
    REG(RCC + 0x48u) |= BIT(8); /* FLASHEN */
    REG(RCC + 0x60u) |= BIT(0); /* SYSCFGEN for MEMRMP.FB_MODE */
    (void)REG(RCC + 0x60u);
    if (!dual_bank_origin() || (SR & (FLASH_BUSY | BIT(15)))) {
        return UFF_ERR_STATE;
    }
    disable_flash_cache();
    opened = true;
    return UFF_OK;
}

static bool fits(uint64_t offset, uint64_t length) {
    return offset <= UFF_BOARD_FLASH_SIZE &&
           length <= UFF_BOARD_FLASH_SIZE - offset;
}

static uff_status_t writable(uint64_t offset, uint64_t length,
                             uint32_t alignment, bool erase) {
    if (!opened || !dual_bank_origin() || (ACR & CACHE_ENABLE)) {
        return UFF_ERR_STATE;
    }
    if (!fits(offset, length)) {
        return UFF_ERR_RANGE;
    }
    if (offset < APP_START || offset >= RESERVED_START ||
        length > RESERVED_START - offset ||
        !uff_stm32_write_allowed(offset, length, erase)) {
        return UFF_ERR_ACCESS;
    }
    if ((offset | length) & (alignment - 1u)) {
        return UFF_ERR_ALIGNMENT;
    }
    return UFF_OK;
}

/* The busy loop executes entirely in SRAM (including its literals). The
 * independent watchdog is started by boot_main before any flash request; it
 * bounds a stuck pulse. */
static RAMFUNC uff_status_t pulse(uint32_t offset, bool erase, uint32_t low,
                                  uint32_t high) {
    uint32_t saved;
    uff_status_t result = UFF_ERR_IO;
    __asm__ volatile("mrs %0, primask\ncpsid i" : "=r"(saved)::"memory");
    if (!(SR & FLASH_BUSY)) {
        if (CR & FLASH_LOCK) {
            KEYR = UINT32_C(0x45670123);
            KEYR = UINT32_C(0xcdef89ab);
        }
        if (!(CR & FLASH_LOCK)) {
            SR = FLASH_CLEAR;
            if (erase) {
                /* PNB counts pages within the selected physical bank. */
                uint32_t mode =
                    BIT(1) | (((offset % BANK_SIZE) / PAGE_SIZE) << 3u);
                if (offset >= BANK_SIZE) {
                    mode |= BIT(11);
                }
                CR = mode;
                CR = mode | BIT(16);
            } else {
                volatile uint32_t* cell =
                    (volatile uint32_t*)(uintptr_t)(UFF_BOARD_FLASH_BASE +
                                                    offset);
                CR = BIT(0);
                cell[0] = low;
                __asm__ volatile("isb" ::: "memory");
                cell[1] = high;
            }
            __asm__ volatile("dsb" ::: "memory");
            while (SR & FLASH_BUSY) {
                __asm__ volatile("nop");
            }
            if (!(SR & FLASH_ERRORS)) {
                result = UFF_OK;
            }
            CR = FLASH_LOCK;
            SR = FLASH_CLEAR;
            __asm__ volatile("dsb\nisb" ::: "memory");
        }
    }
    __asm__ volatile("msr primask, %0" ::"r"(saved) : "memory");
    return result;
}

static uff_status_t read_bytes(void* context, uint64_t offset, void* data,
                               size_t length) {
    (void)context;
    if (!opened) {
        return UFF_ERR_STATE;
    }
    if ((!data && length) || !fits(offset, length)) {
        return UFF_ERR_RANGE;
    }
    volatile const uint8_t* source =
        (volatile const uint8_t*)(uintptr_t)(UFF_BOARD_FLASH_BASE + offset);
    for (size_t i = 0; i < length; ++i) {
        ((uint8_t*)data)[i] = source[i];
    }
    return UFF_OK;
}

static uint32_t load_word(const uint8_t* data) {
    return ((uint32_t)data[3] << 24u) | ((uint32_t)data[2] << 16u) |
           ((uint32_t)data[1] << 8u) | data[0];
}

static uff_status_t program(void* context, uint64_t offset, const void* data,
                            size_t length) {
    (void)context;
    uff_status_t status = writable(offset, length, 8u, false);
    if (status != UFF_OK || (!data && length)) {
        return status != UFF_OK ? status : UFF_ERR_ARGUMENT;
    }
    const uint8_t* input = data;
    for (size_t i = 0; i < length; i += 8u) {
        uint32_t pos = (uint32_t)offset + i;
        volatile const uint32_t* cell =
            (volatile const uint32_t*)(uintptr_t)(UFF_BOARD_FLASH_BASE + pos);
        uint32_t low = load_word(input + i), high = load_word(input + i + 4u);
        if (cell[0] == low && cell[1] == high) {
            continue; /* Preserve erased ECC state for all-ones padding. */
        }
        if (cell[0] != UINT32_MAX || cell[1] != UINT32_MAX) {
            return UFF_ERR_PROGRAM;
        }
        uff_stm32_watchdog_feed();
        status = pulse(pos, false, low, high);
        if (status != UFF_OK || cell[0] != low || cell[1] != high) {
            return UFF_ERR_IO;
        }
    }
    return UFF_OK;
}

static uff_status_t erase_range(void* context, uint64_t offset,
                                uint64_t length) {
    (void)context;
    uff_status_t status = writable(offset, length, PAGE_SIZE, true);
    if (status != UFF_OK) {
        return status;
    }
    for (uint32_t pos = (uint32_t)offset; pos < offset + length;
         pos += PAGE_SIZE) {
        uff_stm32_watchdog_feed();
        status = pulse(pos, true, 0, 0);
        if (status != UFF_OK) {
            return status;
        }
        volatile const uint32_t* page =
            (volatile const uint32_t*)(uintptr_t)(UFF_BOARD_FLASH_BASE + pos);
        for (size_t word = 0; word < PAGE_SIZE / sizeof(*page); ++word) {
            if (page[word] != UINT32_MAX) {
                return UFF_ERR_IO;
            }
        }
    }
    return UFF_OK;
}

static uff_status_t sector_at(void* context, uint64_t offset,
                              uff_sector_t* sector) {
    (void)context;
    if (!sector || offset >= UFF_BOARD_FLASH_SIZE) {
        return UFF_ERR_RANGE;
    }
    sector->offset = (uint32_t)offset & ~(PAGE_SIZE - 1u);
    sector->size = PAGE_SIZE;
    return UFF_OK;
}

static uff_status_t sync_device(void* context) {
    (void)context;
    __asm__ volatile("dsb" ::: "memory");
    return opened && !(SR & (FLASH_BUSY | FLASH_ERRORS)) ? UFF_OK : UFF_ERR_IO;
}

const uff_storage_ops_t uff_stm32_flash_ops = {read_bytes, program, erase_range,
                                               sync_device, sector_at};

bool uff_stm32_maintenance(void) {
    REG(RCC + 0x4cu) |= BIT(2);
    (void)REG(RCC + 0x4cu);
    REG(GPIOC + 0x0cu) = (REG(GPIOC + 0x0cu) & ~(3u << 26u)) | BIT(26);
    REG(GPIOC) &= ~(3u << 26u);
    /* PC13 idle high, B1 or a momentary switch to GND. Require maintained low.
     */
    for (uint32_t i = 0; i < UFF_BOARD_HSI / 1000u; ++i) {
        if (REG(GPIOC + 0x10u) & BIT(13)) {
            return false;
        }
    }
    return true;
}

void uff_stm32_watchdog_feed(void) {
    REG(IWDG) = 0xaaaau;
}

uff_status_t uff_stm32_watchdog_start(void) {
    REG(IWDG) = 0xccccu;
    REG(IWDG) = 0x5555u;
    REG(IWDG + 4u) = 6u; /* /256, reload 4095, LSI nominally 32 kHz. */
    REG(IWDG + 8u) = 0xfffu;
    for (uint32_t i = 0; i < 1000000u; ++i) {
        if (!(REG(IWDG + 0x0cu) & 7u)) {
            uff_stm32_watchdog_feed();
            return UFF_OK;
        }
    }
    return UFF_ERR_IO;
}

void uff_stm32_uart_open(void) {
    REG(RCC + 0x4cu) |= BIT(0);
    REG(RCC + 0x58u) |= BIT(17);
    (void)REG(RCC + 0x58u);
    REG(RCC + 0x38u) |= BIT(17); /* USART2 peripheral reset */
    REG(RCC + 0x38u) &= ~BIT(17);
    REG(RCC + 0x88u) &= ~(3u << 2u); /* PCLK1 = HSI16 */
    REG(GPIOA + 0x20u) = (REG(GPIOA + 0x20u) & ~0xff00u) | 0x7700u;
    REG(GPIOA + 4u) &= ~(BIT(2) | BIT(3));
    REG(GPIOA + 0x0cu) = (REG(GPIOA + 0x0cu) & ~0xf0u) | 0x40u;
    REG(GPIOA) = (REG(GPIOA) & ~0xf0u) | 0xa0u;
    REG(UART + 0x0cu) = (UFF_BOARD_HSI + 57600u) / 115200u;
    REG(UART) = BIT(3) | BIT(2) | BIT(0);
    REG(SYSTICK + 4u) = UFF_BOARD_HSI / 100u - 1u;
    REG(SYSTICK + 8u) = 0u;
    REG(SYSTICK) = BIT(2) | BIT(0);
}

bool uff_stm32_uart_tick(void) {
    return (REG(SYSTICK) & BIT(16)) != 0;
}

bool uff_stm32_uart_receive(uint8_t* byte) {
    uint32_t isr = REG(UART + 0x1cu);
    if (isr & 0x0fu) {
        if (isr & BIT(5)) {
            (void)REG(UART + 0x24u);
        }
        REG(UART + 0x20u) = isr & 0x0fu;
        return false;
    }
    if (!byte || !(isr & BIT(5))) {
        return false;
    }
    *byte = (uint8_t)REG(UART + 0x24u);
    return true;
}

static bool uart_ready(uint32_t mask) {
    for (uint32_t i = 0; i < 100000u; ++i) {
        if (REG(UART + 0x1cu) & mask) {
            return true;
        }
    }
    return false;
}

uff_status_t uff_stm32_uart_send(const uint8_t* data, size_t length) {
    if (!data && length) {
        return UFF_ERR_ARGUMENT;
    }
    for (size_t i = 0; i < length; ++i) {
        if (!uart_ready(BIT(7))) {
            return UFF_ERR_IO;
        }
        REG(UART + 0x28u) = data[i];
    }
    return uart_ready(BIT(6)) ? UFF_OK : UFF_ERR_IO;
}

void uff_stm32_uart_close(void) {
    REG(SYSTICK) = 0u;
    REG(UART) = 0u;
    REG(RCC + 0x58u) &= ~BIT(17);
    REG(GPIOA) |= 0xf0u; /* PA2 and PA3 analog, no pulls */
    REG(GPIOA + 0x0cu) &= ~0xf0u;
    REG(GPIOA + 0x20u) &= ~0xff00u;
    __asm__ volatile("dsb" ::: "memory");
}
