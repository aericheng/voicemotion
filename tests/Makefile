# =============================================================================
# Host-side TDD build — MakeNTU 2026 VoiceMotion firmware
# =============================================================================
# Runs against system gcc (NOT arm-none-eabi) so pure-logic modules under
# src/controller/logic/ can be unit-tested before (and independently of) the
# Cortex-M4F target build. Hardware-facing modules (bsp/, driver/) are
# out-of-scope here and are smoke-tested on real silicon.
#
# Each logic module `<name>.c` is paired with `tests/test_<name>.c` and
# compiled into its own self-contained binary `build/bin/test_<name>`.
# `make test` runs every binary; exit non-zero if any suite fails.
# =============================================================================

CC       ?= gcc
CFLAGS   := -std=c11 -Wall -Wextra -Wpedantic -Werror -O0 -g3 \
            -I unity -I ../src/controller/logic -I ../src/driver/pm30225v_finger \
            -D UNITY_OUTPUT_COLOR
LDFLAGS  :=

BUILD    := build
BIN_DIR  := $(BUILD)/bin

# Logic modules under test. Add one entry per new src/controller/logic/<name>.c
# that has a tests/test_<name>.c peer.
TESTS    := telemetry_packet ptalk hand_control ring_buffer confidence finger_motion energy_accum

# Driver-side suites — the ARMCC-portable .c peers live under
# src/driver/<finger-dir>/. They get their own pattern rule below so
# Make doesn't pick them up via the generic controller rule.
DRIVER_TESTS := pm30225v_telemetry_tx

TEST_BINS        := $(patsubst %,$(BIN_DIR)/test_%,$(TESTS))
DRIVER_TEST_BINS := $(patsubst %,$(BIN_DIR)/test_%,$(DRIVER_TESTS))

.PHONY: all test clean
all: test

test: $(TEST_BINS) $(DRIVER_TEST_BINS)
	@set -e; \
	fail=0; \
	for bin in $(TEST_BINS) $(DRIVER_TEST_BINS); do \
	    printf "\n===== %s =====\n" "$$bin"; \
	    "$$bin" || fail=1; \
	done; \
	if [ $$fail -ne 0 ]; then \
	    printf "\n[FAIL] one or more suites failed\n"; \
	    exit 1; \
	fi; \
	printf "\n[PASS] all suites green\n"

$(BIN_DIR)/test_%: test_%.c ../src/controller/logic/%.c unity/unity.c
	@mkdir -p $(BIN_DIR)
	$(CC) $(CFLAGS) $^ -o $@ $(LDFLAGS)

# Driver-side pattern: driver tests always begin with `pm30225v_` to
# disambiguate from the controller-side suites that share a generic
# `test_%` name. The pattern-stem matches BOTH the peer .c under
# src/driver/pm30225v_finger/ and the test filename.
$(BIN_DIR)/test_pm30225v_%: test_pm30225v_%.c ../src/driver/pm30225v_finger/pm30225v_%.c unity/unity.c
	@mkdir -p $(BIN_DIR)
	$(CC) $(CFLAGS) $^ -o $@ $(LDFLAGS)

clean:
	rm -rf $(BUILD)
