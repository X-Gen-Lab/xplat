BUILD ?= build
HOST_CC ?= cc
AVR_CC ?= avr-gcc
ARM_CC ?= arm-none-eabi-gcc
AVR_NM ?= avr-nm
AVR_OBJCOPY ?= avr-objcopy
ARM_OBJCOPY ?= arm-none-eabi-objcopy
ROOT := ../../..
PLATFORM := $(ROOT)/platform
KERNEL ?= $(ROOT)/examples/hardware/g474-link/build/FreeRTOS-Kernel
ARM_PORT := $(KERNEL)/portable/GCC/ARM_CM4F
CONTRACTS := $(addprefix $(PLATFORM)/contracts/,core time io device execution)
LINK := $(PLATFORM)/components/adapters/link-v1
SESSION := $(PLATFORM)/components/link.session
CRC := $(PLATFORM)/components/foundation.crc16
POSIX := $(PLATFORM)/providers/runtime/posix
AVR := $(PLATFORM)/providers/runtime/avr
FREERTOS := $(PLATFORM)/providers/runtime/freertos
BSP := $(PLATFORM)/providers/bsp/stm32g474
BASE := $(addprefix -I,$(CONTRACTS)) -Os -Wall -Wextra -ffunction-sections -fdata-sections \
    -I$(LINK)/include -I$(CRC)/include -I$(SESSION)/include
COMMON := $(SESSION)/src/session.c $(LINK)/src/link_packet.c $(LINK)/src/xplat_link.c
SERVICE := reference_main.c $(SESSION)/src/link_work.c
LINUX_SOURCES := $(POSIX)/src/executor.c $(POSIX)/src/port.c
LINUX := $(LINUX_SOURCES) $(SERVICE)
HEADERS := $(wildcard $(LINK)/include/*.h $(CRC)/include/*.h $(SESSION)/include/*.h \
    $(addsuffix /*.h,$(CONTRACTS)))
G4DEPS := $(KERNEL)/tasks.c $(KERNEL)/list.c $(ARM_PORT)/port.c $(BSP)/src/startup.c $(PLATFORM)/providers/runtime/freestanding/src/memory.c
NO_HEAP := -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free
ARM_FLAGS := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=softfp -ffreestanding \
    -std=gnu99 -DUSE_FREERTOS -I$(KERNEL)/include -I$(ARM_PORT) -I$(FREERTOS)/include

.PHONY: host avr g474 test
host: $(BUILD)/linux-event-loop
avr: $(BUILD)/avr.hex
g474: $(BUILD)/g474.bin
test: $(BUILD)/contract $(BUILD)/link-work-test $(BUILD)/packet-test $(BUILD)/linux-event-loop $(BUILD)/linux-port-test
	$(BUILD)/link-work-test
	$(BUILD)/packet-test
	$(BUILD)/linux-port-test
	$(BUILD)/contract
	python3 linux_stream.py $(BUILD)/linux-event-loop

$(BUILD):
	mkdir -p "$@"
$(BUILD)/linux-event-loop: $(LINUX) $(POSIX)/include/port.h $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror -I$(POSIX)/include $(LINUX) $(COMMON) -Wl,-Map,"$(BUILD)/linux-event-loop.map" -o "$@"
$(BUILD)/link-work-test: $(SESSION)/tests/test_link_work.c $(SESSION)/src/link_work.c $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror $(SESSION)/tests/test_link_work.c $(SESSION)/src/link_work.c $(COMMON) -o "$@"
$(BUILD)/packet-test: $(LINK)/tests/test_packet_api.c $(LINK)/src/link_packet.c $(LINK)/src/xplat_link.c $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror $(LINK)/tests/test_packet_api.c $(LINK)/src/link_packet.c $(LINK)/src/xplat_link.c -o "$@"
$(BUILD)/contract: $(SESSION)/tests/test_session.c $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror $(SESSION)/tests/test_session.c $(COMMON) -o "$@"
AVR_FLAGS := -std=c99 -Werror -mmcu=atmega328p -DF_CPU=16000000UL -DBAUD=9600
AVR_OBJECTS := $(BUILD)/avr-main.o $(BUILD)/avr-executor.o $(BUILD)/avr-work.o $(BUILD)/avr-packet.o $(BUILD)/avr-session.o $(BUILD)/avr-link.o
$(BUILD)/avr-main.o: AVR_FLAGS += -DRT_REFERENCE_RX=16 -DRT_REFERENCE_BUDGET=8
$(BUILD)/avr-main.o: reference_main.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-packet.o: $(LINK)/src/link_packet.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-work.o: $(SESSION)/src/link_work.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-executor.o: $(AVR)/src/executor.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-session.o: $(SESSION)/src/session.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-link.o: $(LINK)/src/xplat_link.c $(HEADERS) Makefile | $(BUILD)
$(AVR_OBJECTS):
	$(AVR_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) $(AVR_FLAGS) -c "$<" -o "$@"

$(BUILD)/avr.elf: $(AVR_OBJECTS)
	$(AVR_CC) $(AVR_FLAGS) $(EXTRA_CFLAGS) $(AVR_OBJECTS) $(NO_HEAP) -Wl,--gc-sections,-Map,"$(BUILD)/avr.map" -o "$@"
$(BUILD)/g474.elf: $(FREERTOS)/src/executor.c $(SERVICE) $(COMMON) $(G4DEPS) $(HEADERS) $(BSP)/linker/g474.ld $(FREERTOS)/include/FreeRTOSConfig.h $(wildcard $(KERNEL)/include/*.h $(ARM_PORT)/*.h) Makefile | $(BUILD)
	$(ARM_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) $(ARM_FLAGS) $(FREERTOS)/src/executor.c $(SERVICE) $(COMMON) $(G4DEPS) \
	    -nostdlib -T$(BSP)/linker/g474.ld -Wl,--gc-sections,-Map,"$(BUILD)/g474.map" -lgcc -o "$@"

$(BUILD)/avr.hex: $(BUILD)/avr.elf
	$(AVR_OBJCOPY) -O ihex -R .eeprom "$<" "$@"
$(BUILD)/g474.bin: $(BUILD)/g474.elf
	$(ARM_OBJCOPY) -O binary "$<" "$@"

SIM_CFLAGS ?= -I/usr/include/simavr
SIM_LIBS ?= -lsimavr
.PHONY: avr-test
avr-test: $(BUILD)/avr.elf $(BUILD)/avr-activity $(BUILD)/avr-replay
	python3 $(AVR)/tests/no_heap.py $(AVR_NM) $(BUILD)/avr.elf
	$(BUILD)/avr-activity $(BUILD)/avr.elf
	python3 $(AVR)/tests/check_uart.py --sim $(BUILD)/avr-replay --elf $(BUILD)/avr.elf
$(BUILD)/avr-activity: $(AVR)/tests/avr_activity.c | $(BUILD)
	$(HOST_CC) -std=c99 -Wall -Wextra -Werror $(SIM_CFLAGS) "$<" $(SIM_LIBS) -o "$@"
$(BUILD)/avr-replay: $(AVR)/tests/uart_sim.c | $(BUILD)
	$(HOST_CC) -std=c99 -Wall -Wextra -Werror $(SIM_CFLAGS) "$<" $(SIM_LIBS) -o "$@"

$(BUILD)/linux-port-test: $(POSIX)/tests/test_linux_port.c $(LINUX_SOURCES) $(POSIX)/include/port.h $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror -UNDEBUG -I$(POSIX)/include $(POSIX)/tests/test_linux_port.c $(LINUX_SOURCES) -o "$@"

.PHONY: sdk-sanitize
sdk-sanitize:
	$(MAKE) -C $(PLATFORM)/components/stream-transfer sanitize CC="$(HOST_CC)" BUILD="$(abspath $(BUILD))/stream-transfer"
