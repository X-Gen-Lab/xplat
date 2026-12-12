BUILD ?= build
CC ?= cc
INCLUDES := -Iinclude -I../../contracts/core -I../../contracts/io -I../../contracts/time
SOURCES := src/xp_transfer.c tests/test_transfer.c
HEADERS := include/xp_transfer.h ../../contracts/core/rt_status.h ../../contracts/io/rt_stream.h ../../contracts/time/rt_time.h
FLAGS := -std=c99 -O1 -g -Wall -Wextra -Werror -pedantic -UNDEBUG
SANITIZERS := -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer

.PHONY: test sanitize
test: $(BUILD)/contract-test
	"$<"

sanitize: $(BUILD)/contract-sanitize
	"$<"

$(BUILD):
	mkdir -p "$@"

$(BUILD)/contract-test: $(SOURCES) $(HEADERS) Makefile | $(BUILD)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(FLAGS) $(INCLUDES) $(SOURCES) $(LDFLAGS) -o "$@"

$(BUILD)/contract-sanitize: $(SOURCES) $(HEADERS) Makefile | $(BUILD)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(FLAGS) $(SANITIZERS) $(INCLUDES) $(SOURCES) $(LDFLAGS) -o "$@"
