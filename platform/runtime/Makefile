BUILD ?= build
HOST_CC ?= cc
AVR_CC ?= avr-gcc
ARM_CC ?= arm-none-eabi-gcc
AVR_NM ?= avr-nm
AVR_OBJCOPY ?= avr-objcopy
ARM_OBJCOPY ?= arm-none-eabi-objcopy
KERNEL ?= ../ports/g474/build/FreeRTOS-Kernel
ARM_PORT := $(KERNEL)/portable/GCC/ARM_CM4F
CONTRACTS := ../contracts/core ../contracts/time ../contracts/io ../contracts/device ../contracts/execution
BASE := $(addprefix -I,$(CONTRACTS)) -Os -Wall -Wextra -ffunction-sections -fdata-sections -Icommon -I../sdk/include
COMMON := common/session.c common/link_packet.c ../sdk/src/xplat_link.c
SERVICE := common/reference_main.c common/link_work.c
LINUX := linux/executor.c linux/port.c $(SERVICE)
HEADERS := $(wildcard common/*.h ../sdk/include/xplat*.h $(addsuffix /*.h,$(CONTRACTS)))
G4_BASE := ../ports/g474
G4DEPS := $(KERNEL)/tasks.c $(KERNEL)/list.c $(ARM_PORT)/port.c $(G4_BASE)/startup.c $(G4_BASE)/freestanding.c
NO_HEAP := -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free
ARM_FLAGS := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=softfp -ffreestanding \
    -std=gnu99 -DUSE_FREERTOS -I$(KERNEL)/include -I$(ARM_PORT) -I$(G4_BASE)

.PHONY: host avr g474 test
host: $(BUILD)/linux-event-loop
avr: $(BUILD)/avr.hex
g474: $(BUILD)/g474.bin
test: $(BUILD)/contract $(BUILD)/link-work-test $(BUILD)/packet-test $(BUILD)/linux-event-loop $(BUILD)/linux-port-test
	$(BUILD)/link-work-test
	$(BUILD)/packet-test
	$(BUILD)/linux-port-test
	$(BUILD)/contract
	python3 tests/linux_stream.py $(BUILD)/linux-event-loop

$(BUILD):
	mkdir -p "$@"
$(BUILD)/linux-event-loop: $(LINUX) linux/port.h $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror $(LINUX) $(COMMON) -Wl,-Map,"$(BUILD)/linux-event-loop.map" -o "$@"
$(BUILD)/link-work-test: tests/test_link_work.c common/link_work.c $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror tests/test_link_work.c common/link_work.c $(COMMON) -o "$@"
$(BUILD)/packet-test: tests/test_packet_api.c common/link_packet.c ../sdk/src/xplat_link.c $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror tests/test_packet_api.c common/link_packet.c ../sdk/src/xplat_link.c -o "$@"
$(BUILD)/contract: tests/test_session.c $(COMMON) $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror tests/test_session.c $(COMMON) -o "$@"
AVR_FLAGS := -std=c99 -Werror -mmcu=atmega328p -DF_CPU=16000000UL -DBAUD=9600
AVR_OBJECTS := $(BUILD)/avr-main.o $(BUILD)/avr-executor.o $(BUILD)/avr-work.o $(BUILD)/avr-packet.o $(BUILD)/avr-session.o $(BUILD)/avr-link.o
$(BUILD)/avr-main.o: AVR_FLAGS += -DRT_REFERENCE_RX=16 -DRT_REFERENCE_BUDGET=8
$(BUILD)/avr-main.o: common/reference_main.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-packet.o: common/link_packet.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-work.o: common/link_work.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-executor.o: avr/executor.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-session.o: common/session.c $(HEADERS) Makefile | $(BUILD)
$(BUILD)/avr-link.o: ../sdk/src/xplat_link.c $(HEADERS) Makefile | $(BUILD)
$(AVR_OBJECTS):
	$(AVR_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) $(AVR_FLAGS) -c "$<" -o "$@"

$(BUILD)/avr.elf: $(AVR_OBJECTS)
	$(AVR_CC) $(AVR_FLAGS) $(EXTRA_CFLAGS) $(AVR_OBJECTS) $(NO_HEAP) -Wl,--gc-sections,-Map,"$(BUILD)/avr.map" -o "$@"
$(BUILD)/g474.elf: g474/executor.c $(SERVICE) $(COMMON) $(G4DEPS) $(HEADERS) $(G4_BASE)/g474.ld $(G4_BASE)/FreeRTOSConfig.h $(wildcard $(KERNEL)/include/*.h $(ARM_PORT)/*.h) Makefile | $(BUILD)
	$(ARM_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) $(ARM_FLAGS) g474/executor.c $(SERVICE) $(COMMON) $(G4DEPS) \
	    -nostdlib -T$(G4_BASE)/g474.ld -Wl,--gc-sections,-Map,"$(BUILD)/g474.map" -lgcc -o "$@"

$(BUILD)/avr.hex: $(BUILD)/avr.elf
	$(AVR_OBJCOPY) -O ihex -R .eeprom "$<" "$@"
$(BUILD)/g474.bin: $(BUILD)/g474.elf
	$(ARM_OBJCOPY) -O binary "$<" "$@"

SIM_CFLAGS ?= -I/usr/include/simavr
SIM_LIBS ?= -lsimavr
.PHONY: avr-test
avr-test: $(BUILD)/avr.elf $(BUILD)/avr-activity $(BUILD)/avr-replay
	python3 tests/no_heap.py $(AVR_NM) $(BUILD)/avr.elf
	$(BUILD)/avr-activity $(BUILD)/avr.elf
	python3 ../ports/avr/check_uart.py --sim $(BUILD)/avr-replay --elf $(BUILD)/avr.elf
$(BUILD)/avr-activity: tests/avr_activity.c | $(BUILD)
	$(HOST_CC) -std=c99 -Wall -Wextra -Werror $(SIM_CFLAGS) "$<" $(SIM_LIBS) -o "$@"
$(BUILD)/avr-replay: ../ports/avr/uart_sim.c | $(BUILD)
	$(HOST_CC) -std=c99 -Wall -Wextra -Werror $(SIM_CFLAGS) "$<" $(SIM_LIBS) -o "$@"

$(BUILD)/linux-port-test: tests/test_linux_port.c linux/port.c linux/executor.c linux/port.h $(HEADERS) Makefile | $(BUILD)
	$(HOST_CC) $(CPPFLAGS) $(BASE) $(EXTRA_CFLAGS) -std=c99 -Werror -UNDEBUG -Ilinux tests/test_linux_port.c linux/port.c linux/executor.c -o "$@"

.PHONY: sdk-sanitize
sdk-sanitize:
	$(MAKE) -C ../components/stream-transfer sanitize CC="$(HOST_CC)" BUILD="$(abspath $(BUILD))/stream-transfer"
