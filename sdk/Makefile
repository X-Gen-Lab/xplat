CC ?= cc
CFLAGS ?= -Os
WARNINGS = -std=c99 -Wall -Wextra -Wpedantic -Werror
OUT ?= build/link-demo
SRC = src/xplat_link.c

.PHONY: app test
app:
	@mkdir -p "$$(dirname "$(OUT)")"
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -Iinclude $(SRC) examples/host_demo.c $(LDFLAGS) -o "$(OUT)"

test:
	@set -eu; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -Iinclude $(SRC) tests/link_contracts.c $(LDFLAGS) -o "$$tmp/link-test"; \
	"$$tmp/link-test"
