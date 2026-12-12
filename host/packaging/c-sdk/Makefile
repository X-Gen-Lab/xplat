CC ?= cc
CFLAGS ?= -Os
WARNINGS = -std=c99 -Wall -Wextra -Wpedantic -Werror
OUT ?= build/link-demo
PREFIX ?= /usr/local
DESTDIR ?=
FOUNDATION = crc16 codec ringbuffer fsm logger
SRC = src/xplat_link.c

.PHONY: app test install
app:
	@mkdir -p "$$(dirname "$(OUT)")"
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -Iinclude $(SRC) examples/host_demo.c $(LDFLAGS) -o "$(OUT)"

test:
	@set -eu; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -Iinclude $(SRC) tests/link_contracts.c $(LDFLAGS) -o "$$tmp/link-test"; \
	"$$tmp/link-test"; \
	for component in $(FOUNDATION); do \
	    $(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -UNDEBUG -Iinclude \
	        "tests/$${component}_test.c" $(LDFLAGS) -o "$$tmp/$$component"; \
	    "$$tmp/$$component"; \
	done; \
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -UNDEBUG -DXPLAT_LOG_ENABLED=1 \
	    -Iinclude tests/logger_test.c $(LDFLAGS) -o "$$tmp/logger-on"; \
	"$$tmp/logger-on"

install:
	@set -eu; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -Iinclude -c $(SRC) -o "$$tmp/link.o"; \
	$(AR) rcs "$$tmp/libxplat_link.a" "$$tmp/link.o"; \
	install -d "$(DESTDIR)$(PREFIX)/include" "$(DESTDIR)$(PREFIX)/lib"; \
	install -m 644 include/xplat_*.h "$(DESTDIR)$(PREFIX)/include/"; \
	install -m 644 "$$tmp/libxplat_link.a" "$(DESTDIR)$(PREFIX)/lib/"
