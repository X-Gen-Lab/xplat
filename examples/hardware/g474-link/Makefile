MODE ?= bare
CROSS ?= arm-none-eabi-
ROOT := ../../..
LINK := $(ROOT)/platform/components/adapters/link-v1
CRC := $(ROOT)/platform/components/foundation.crc16
BSP := $(ROOT)/platform/providers/bsp/stm32g474
FREERTOS := $(ROOT)/platform/providers/runtime/freertos
BUILD ?= build/$(MODE)
OUT := $(BUILD)
CFLAGS := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=softfp -Os -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -I$(LINK)/include -I$(CRC)/include
SRC := $(BSP)/src/startup.c app.c $(LINK)/src/xplat_link.c
ifeq ($(MODE),freertos)
KERNEL ?= build/FreeRTOS-Kernel
PORT := $(KERNEL)/portable/GCC/ARM_CM4F
CFLAGS += -DUSE_FREERTOS -I$(KERNEL)/include -I$(PORT) -I$(FREERTOS)/include
SRC += $(KERNEL)/tasks.c $(KERNEL)/list.c $(PORT)/port.c $(ROOT)/platform/providers/runtime/freestanding/src/memory.c
else ifneq ($(MODE),bare)
$(error Unsupported MODE '$(MODE)')
endif
.PHONY: all
all:
	mkdir -p $(OUT)
	$(CROSS)gcc $(CPPFLAGS) $(CFLAGS) $(SRC) -nostdlib -T$(BSP)/linker/g474.ld -Wl,--gc-sections,-Map,$(OUT)/link.map -lgcc -o $(OUT)/app.elf
	$(CROSS)objcopy -O binary $(OUT)/app.elf $(OUT)/app.bin
	$(CROSS)size $(OUT)/app.elf
