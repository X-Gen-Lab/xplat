AVR_CC ?= avr-gcc
AVR_SIZE ?= avr-size
AVR_OBJCOPY ?= avr-objcopy
HOST_CC ?= cc
SIM_CFLAGS ?= -I/usr/include/simavr
SIM_LIBS ?= -lsimavr
BUILD ?= build

SDK = ../../sdk
FLAGS = -mmcu=atmega328p -DF_CPU=16000000UL -DBAUD=9600 -Os -std=c99 \
        -Wall -Wextra -Werror -ffunction-sections -fdata-sections
ELF = $(BUILD)/link-echo.elf
HEX = $(BUILD)/link-echo.hex

.PHONY: all size sim
all: $(HEX) size

$(BUILD):
	mkdir -p "$@"

$(ELF): main.c $(SDK)/src/xplat_link.c $(SDK)/include/xplat_link.h $(SDK)/include/xplat_crc16.h Makefile | $(BUILD)
	$(AVR_CC) $(FLAGS) $(EXTRA_CFLAGS) -I$(SDK)/include main.c $(SDK)/src/xplat_link.c \
	    -Wl,--gc-sections,-Map,"$(BUILD)/link-echo.map" -o "$@"

$(HEX): $(ELF)
	$(AVR_OBJCOPY) -O ihex -R .eeprom "$<" "$@"

size: $(ELF)
	$(AVR_SIZE) "$<"

$(BUILD)/uart-sim: uart_sim.c Makefile | $(BUILD)
	$(HOST_CC) -std=c99 -O2 -Wall -Wextra -Werror $(SIM_CFLAGS) $< $(SIM_LIBS) -o "$@"

sim: $(ELF) $(BUILD)/uart-sim
	"$(BUILD)/uart-sim" "$(ELF)"

$(BUILD)/link-contracts.o: $(SDK)/tests/link_contracts.c $(SDK)/include/xplat_link.h contract_report.h Makefile | $(BUILD)
	$(AVR_CC) $(FLAGS) -I$(SDK)/include -include contract_report.h \
	    -Dmain=xplat_contracts_main -c $< -o "$@"

$(BUILD)/link-contracts.elf: contract_main.c contract_report.h $(BUILD)/link-contracts.o $(SDK)/src/xplat_link.c $(SDK)/include/xplat_crc16.h
	$(AVR_CC) $(FLAGS) -I$(SDK)/include contract_main.c "$(BUILD)/link-contracts.o" \
	    $(SDK)/src/xplat_link.c -Wl,--gc-sections -o "$@"

.PHONY: contract-sim
contract-sim: $(BUILD)/link-contracts.elf $(BUILD)/uart-sim
	"$(BUILD)/uart-sim" "$(BUILD)/link-contracts.elf" --contracts

.PHONY: golden-sim
golden-sim: $(BUILD)/uart-sim
	python3 check_uart.py --sim "$(BUILD)/uart-sim"
