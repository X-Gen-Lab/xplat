MODE ?= bare
CROSS ?= arm-none-eabi-
SDK := ../../sdk
BUILD ?= build/$(MODE)
OUT := $(BUILD)
CFLAGS := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=softfp -Os -std=gnu99 -ffreestanding -ffunction-sections -fdata-sections -I$(SDK)/include -I.
SRC := startup.c app.c $(SDK)/src/xplat_link.c
ifeq ($(MODE),freertos)
KERNEL ?= build/FreeRTOS-Kernel
PORT := $(KERNEL)/portable/GCC/ARM_CM4F
CFLAGS += -DUSE_FREERTOS -I$(KERNEL)/include -I$(PORT)
SRC += $(KERNEL)/tasks.c $(KERNEL)/list.c $(PORT)/port.c freestanding.c
else ifneq ($(MODE),bare)
$(error Unsupported MODE '$(MODE)')
endif
.PHONY: all
all:
	mkdir -p $(OUT)
	$(CROSS)gcc $(CPPFLAGS) $(CFLAGS) $(SRC) -nostdlib -Tg474.ld -Wl,--gc-sections,-Map,$(OUT)/link.map -lgcc -o $(OUT)/app.elf
	$(CROSS)objcopy -O binary $(OUT)/app.elf $(OUT)/app.bin
	$(CROSS)size $(OUT)/app.elf
