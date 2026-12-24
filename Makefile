# hybrid-llms - build with `make`, install with `make install` (PREFIX=~/.local by default).
# Portable C11 + POSIX threads. Uses libcurl for backend HTTP. Works with Apple clang and gcc.

CC      ?= cc
PREFIX  ?= $(HOME)/.local
BINDIR  ?= $(PREFIX)/bin
# Keep the dashboard relocatable alongside the executables.
UI_ROOT := $(BINDIR)/../share/hybrid-llms
UIDIR   := $(UI_ROOT)/UI
UI_FILES := serve.py cloud_agents.py cloud_plan.py cloud_team.py cloud_tree.py cloud_fleet.py cloud_workspace.py cloud.js cloud.css hub.py downloads.py hardware.py library.py index.html runtime.js panel.js settings.js settings.css models.js models.css style.css handoff.webp \
            fonts/instrument-serif.woff2 fonts/instrument-serif-italic.woff2 fonts/space-mono.woff2 \
            fonts/Instrument-Serif-OFL.txt fonts/Space-Mono-OFL.txt
CFLAGS  ?= -O2
override CFLAGS += -std=c11 -Wall -Wextra -Wshadow -Wno-unused-parameter -D_DARWIN_C_SOURCE -D_DEFAULT_SOURCE -Isrc
LDLIBS  += -lpthread -lm -lcurl

RUSTLIB := build/cargo/release/libhybrid_research.a
ifeq ($(shell uname -s),Darwin)
LDLIBS += -framework Security -framework CoreFoundation
else
LDLIBS += -ldl
endif

SRCS := src/util.c src/json.c src/config.c src/http.c src/proc.c src/engine.c src/local.c \
        src/cloud.c src/team.c src/research.c src/hybrid.c src/mcp.c src/server.c src/ui_events.c
OBJS := $(SRCS:src/%.c=build/%.o)
BIN  := build/hybrid-llms

.PHONY: all clean install uninstall test debug check ui

TUI := build/tui/release/hybrid-tui

all: $(BIN) $(TUI)

ui: $(BIN)
	python3 UI/serve.py

$(TUI): tui/Cargo.toml tui/Cargo.lock $(wildcard tui/src/*.rs) tui/assets/silk.luma tui/assets/title.mask | build
	cargo build --locked --release --manifest-path tui/Cargo.toml --target-dir build/tui

build:
	mkdir -p build

build/%.o: src/%.c src/*.h | build
	$(CC) $(CFLAGS) -c $< -o $@

$(RUSTLIB): research/Cargo.toml research/Cargo.lock $(wildcard research/src/*.rs) | build
	cargo build --manifest-path research/Cargo.toml --lib --release --locked --target-dir build/cargo

$(BIN): $(OBJS) build/main.o $(RUSTLIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

# Compile-only check of every source (no binary is run).
check:
	@for f in $(SRCS) src/main.c tests/test_units.c; do \
		$(CC) $(CFLAGS) -Werror -fsyntax-only $$f || exit 1; \
	done
	@echo "check: ok"

debug: clean
	$(MAKE) CFLAGS="-O0 -g -fsanitize=address,undefined" LDFLAGS="-fsanitize=address,undefined"

build/test_units: tests/test_units.c $(OBJS) $(RUSTLIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

test: $(BIN) $(TUI) build/test_units
	cargo test --locked --manifest-path tui/Cargo.toml --target-dir build/tui
	cargo test --locked --manifest-path research/Cargo.toml
	./build/test_units
	sh tests/test_mcp.sh ./$(BIN)
	python3 tests/test_models.py
	python3 tests/test_features.py
	python3 tests/test_cloud.py
	python3 tests/test_cloud_projects.py
	python3 tests/test_server.py ./$(BIN)
	python3 tests/test_tui.py ./$(TUI)

install: $(BIN) $(TUI)
	mkdir -p "$(BINDIR)" "$(UIDIR)/fonts"
	install -m 0755 $(BIN) "$(BINDIR)/hybrid-llms"
	install -m 0755 $(TUI) scripts/hybrid-codex "$(BINDIR)/"
	set -e; for file in $(UI_FILES); do install -m 0644 "UI/$$file" "$(UIDIR)/$$file"; done
	install -m 0755 scripts/hybrid-ui "$(BINDIR)/hybrid-ui"

uninstall:
	rm -f "$(BINDIR)/hybrid-llms" "$(BINDIR)/hybrid-tui" "$(BINDIR)/hybrid-codex" "$(BINDIR)/hybrid-ui"
	set -e; for file in $(UI_FILES); do rm -f "$(UIDIR)/$$file"; done
	rmdir "$(UIDIR)/fonts" "$(UIDIR)" "$(UI_ROOT)" 2>/dev/null || true

clean:
	rm -rf build
