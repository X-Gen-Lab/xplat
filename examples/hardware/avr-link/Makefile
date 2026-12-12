AVR_CC ?= avr-gcc
AVR_SIZE ?= avr-size
AVR_OBJCOPY ?= avr-objcopy
HOST_CC ?= cc
SIM_CFLAGS ?= -I/usr/include/simavr
SIM_LIBS ?= -lsimavr
BUILD ?= build

ROOT := ../../..
LINK := $(ROOT)/platform/components/adapters/link-v1
CRC := $(ROOT)/platform/components/foundation.crc16
PROBES := $(ROOT)/platform/providers/runtime/avr/tests
LINK_INCLUDES := -I$(LINK)/include -I$(CRC)/include
FLAGS = -mmcu=atmega328p -DF_CPU=16000000UL -DBAUD=9600 -Os -std=c99 \
        -Wall -Wextra -Werror -ffunction-sections -fdata-sections
ELF = $(BUILD)/link-echo.elf
HEX = $(BUILD)/link-echo.hex

.PHONY: all size sim
all: $(HEX) size

$(BUILD):
	mkdir -p "$@"

LINK_HEADERS := $(LINK)/include/xplat_link.h $(CRC)/include/xplat_crc16.h
APP_OBJECTS := $(BUILD)/link-main.o $(BUILD)/xplat-link.o

$(BUILD)/link-main.o: main.c $(LINK_HEADERS) Makefile | $(BUILD)
$(BUILD)/xplat-link.o: $(LINK)/src/xplat_link.c $(LINK_HEADERS) Makefile | $(BUILD)
$(APP_OBJECTS):
	$(AVR_CC) $(FLAGS) $(EXTRA_CFLAGS) $(LINK_INCLUDES) -c "$<" -o "$@"

$(ELF): $(APP_OBJECTS)
	$(AVR_CC) $(FLAGS) $(EXTRA_CFLAGS) $(APP_OBJECTS) -Wl,--gc-sections,-Map,"$(BUILD)/link-echo.map" -o "$@"

$(HEX): $(ELF)
	$(AVR_OBJCOPY) -O ihex -R .eeprom "$<" "$@"

size: $(ELF)
	$(AVR_SIZE) "$<"

$(BUILD)/uart-sim: $(PROBES)/uart_sim.c Makefile | $(BUILD)
	$(HOST_CC) -std=c99 -O2 -Wall -Wextra -Werror $(SIM_CFLAGS) $< $(SIM_LIBS) -o "$@"

sim: $(ELF) $(BUILD)/uart-sim
	"$(BUILD)/uart-sim" "$(ELF)"

$(BUILD)/link-contracts.o: $(LINK)/tests/link_contracts.c $(LINK)/include/xplat_link.h contract_report.h Makefile | $(BUILD)
	$(AVR_CC) $(FLAGS) $(LINK_INCLUDES) -include contract_report.h \
	    -Dmain=xplat_contracts_main -c $< -o "$@"

$(BUILD)/contract-main.o: contract_main.c contract_report.h $(LINK_HEADERS) Makefile | $(BUILD)
	$(AVR_CC) $(FLAGS) $(LINK_INCLUDES) -c "$<" -o "$@"

$(BUILD)/link-contracts.elf: $(BUILD)/contract-main.o $(BUILD)/link-contracts.o $(BUILD)/xplat-link.o
	$(AVR_CC) $(FLAGS) $^ -Wl,--gc-sections -o "$@"

.PHONY: contract-sim
contract-sim: $(BUILD)/link-contracts.elf $(BUILD)/uart-sim
	"$(BUILD)/uart-sim" "$(BUILD)/link-contracts.elf" --contracts

.PHONY: golden-sim
golden-sim: $(BUILD)/uart-sim
	python3 $(PROBES)/check_uart.py --sim "$(BUILD)/uart-sim"
