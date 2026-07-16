# =============================================================================
# PM32F407 hello firmware — M0e smoke test (LED blink + USART1 puts)
# =============================================================================
# Requires: Arm GNU Toolchain 15.2.Rel1 on PATH
#           /opt/arm-gnu-toolchain-15.2/bin
#
# Requires for full `make` link target:
#   - startup_pm32f407.S (landed via PR #44, on main)
#   - pm32f407.ld        (landed via PR #44, on main)
#   - vendor/PM32F407_pack extracted at repo root (see CLAUDE.md §5)
#
# The `compile-check` target builds main.c to an object file only, so it
# works even in stripped-down clones without the vendor pack extracted.
# =============================================================================

TARGET    := hello

# Plain `make` runs the full build as the README + header both promise.
# Without this, Make picks the first target (help) and confuses users.
.DEFAULT_GOAL := all

# Auto-locate Arm GNU Toolchain. Add the install prefix to PATH for this
# make run only, so sub-shells (including CI's non-login shell) can find
# arm-none-eabi-gcc without the user having to `source
# /etc/profile.d/arm-gnu-toolchain.sh` first.
ARM_TOOLCHAIN_BIN := /opt/arm-gnu-toolchain-15.2/bin
ifeq ($(shell command -v arm-none-eabi-gcc 2>/dev/null),)
  ifneq ($(wildcard $(ARM_TOOLCHAIN_BIN)/arm-none-eabi-gcc),)
    export PATH := $(ARM_TOOLCHAIN_BIN):$(PATH)
  endif
endif

CROSS     := arm-none-eabi-
CC        := $(CROSS)gcc
OBJCOPY   := $(CROSS)objcopy
SIZE      := $(CROSS)size

# Vendor paths (vendor/ is gitignored at repo root; extract via CLAUDE.md §5).
#
# Two legitimate locations exist after extraction:
#   1. <repo>/vendor/PM32F407_pack       — canonical path documented in
#      CLAUDE.md §5. Fresh clones + CI land here after the unzip step.
#   2. src/controller/hello/vendor/…     — local drift artifact that
#      predates the canonical layout. Kept so historical checkouts with
#      the hello-local extraction keep working without a second unzip.
#
# $(firstword $(wildcard A) $(wildcard B)) returns the first candidate
# that exists. If neither is present, VENDOR stays empty and the ifeq
# below falls back to the canonical path so `verify-vendor` has a
# deterministic string to print. Issue #37.
VENDOR    := $(firstword \
                 $(wildcard $(abspath $(CURDIR)/../../../vendor/PM32F407_pack)) \
                 $(wildcard $(abspath $(CURDIR)/vendor/PM32F407_pack)))
ifeq ($(VENDOR),)
  VENDOR := $(abspath $(CURDIR)/../../../vendor/PM32F407_pack)
endif
CMSIS_INC := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Include
CORE_INC  := $(VENDOR)/Libraries/CMSIS/CM4/Core

CFLAGS    := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
CFLAGS    += -Os -g3 -ffunction-sections -fdata-sections
CFLAGS    += -Wall -Wextra -Wpedantic -std=c11
CFLAGS    += -Wno-unknown-pragmas
CFLAGS    += -DPM32F407xx -DPM32F40_41xxx
CFLAGS    += -I. -I$(CMSIS_INC) -I$(CORE_INC)
# -MMD emits a GCC-generated .d dep file next to each .o; -MP adds phony
# targets for every header so renaming a header doesn't break make. The
# `-include` at the tail of this file then consumes those .d files so
# editing a vendor header triggers main.o rebuild. Issue #38.
CFLAGS    += -MMD -MP

LDFLAGS   := -T pm32f407.ld
LDFLAGS   += -Wl,--gc-sections -Wl,-Map=$(TARGET).map
LDFLAGS   += -specs=nano.specs -specs=nosys.specs
LDFLAGS   += -Wl,--print-memory-usage

SRCS_C    := main.c
SRCS_S    := startup_pm32f407.S

OBJS      := $(SRCS_C:.c=.o) $(SRCS_S:.S=.o)

.PHONY: all compile-check size clean flash flash-jlink verify-deps verify-vendor verify-p3-files help

help:
	@printf 'Targets:\n'
	@printf '  compile-check   — compile main.c to .o only (works without P3 files)\n'
	@printf '  all             — full link, produces $(TARGET).elf + $(TARGET).bin\n'
	@printf '                    (startup_pm32f407.S + pm32f407.ld on main via PR #44)\n'
	@printf '  flash-jlink     — flash $(TARGET).bin via Segger JLink.exe (STM32F407ZG) [default]\n'
	@printf '  flash           — pyOCD flash $(TARGET).elf via J-Link (needs Metawells DFP)\n'
	@printf '  size            — arm-none-eabi-size on the produced ELF\n'
	@printf '  clean           — rm *.o *.elf *.bin *.map\n'

# Compile-only check — uses the same CFLAGS as the real build so the
# Makefile + main.c are verifiable TODAY without waiting on P3. The
# verify-vendor prereq makes fresh-clone failures print the friendly
# unzip hint BEFORE GCC blows up on a missing pm32f4xx.h. Issue #37.
compile-check: verify-vendor main.o
	@printf '\n✓ main.c compiles clean with arm-none-eabi-gcc + vendor pm32f4xx.h\n'
	@printf '  object size:\n'
	@$(SIZE) main.o

all: verify-deps $(TARGET).elf $(TARGET).bin size

# Split verification into two cheap targets so `compile-check` can depend
# on just `verify-vendor` — the P3 startup/ld files aren't needed for an
# object-only build, and asking for them would confuse contributors who
# only wanted to try the compile step. Issue #37.
verify-vendor:
	@if [ ! -d "$(VENDOR)" ]; then \
	    printf 'ERROR: vendor extraction missing at %s\n' "$(VENDOR)"; \
	    printf '  Fix (from the repo root):\n'; \
	    printf '    unzip "PM32F407/PM32F407pack包和例程.zip" -d vendor/PM32F407_pack\n'; \
	    printf '  Running that inside a tarball/source export without .git/\n'; \
	    printf '  is fine — the command does not depend on git.\n'; \
	    printf '  (See CLAUDE.md §5 for the full extraction recipe.)\n'; \
	    exit 1; \
	fi

verify-p3-files:
	@missing=0; \
	for f in startup_pm32f407.S pm32f407.ld; do \
	    if [ ! -f "$$f" ]; then \
	        printf 'ERROR: %s missing.\n' "$$f"; \
	        printf '  These files live on main; if your working tree lacks\n'; \
	        printf '  them, restore with:\n'; \
	        printf '    git checkout main -- src/controller/hello/%s\n' "$$f"; \
	        printf '  (Landed by PR #44 / issue #7 — see CLAUDE.md §3 PM32F407ZGT7.)\n'; \
	        missing=1; \
	    fi; \
	done; \
	[ $$missing -eq 0 ]

verify-deps: verify-vendor verify-p3-files
	@if [ ! -f "$(PYOCD_PACK)" ]; then \
	    printf 'WARN: Metawells DFP not found at %s (needed by `make flash`,\n' "$(PYOCD_PACK)"; \
	    printf '      not by `make all`). Extract vendor/ per CLAUDE.md §5 or override PYOCD_PACK.\n'; \
	fi

$(TARGET).elf: $(OBJS) pm32f407.ld
	$(CC) $(CFLAGS) $(OBJS) -o $@ $(LDFLAGS)

%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

%.o: %.S
	$(CC) $(CFLAGS) -c $< -o $@

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

size: $(TARGET).elf
	$(SIZE) $<

# Flash target + probe are override-able so teammates on different
# pyOCD target aliases or different probes don't have to edit this
# Makefile.
#
# The target name `pm32f407zgt7` is what the vendor CMSIS-Pack actually
# exposes (earlier draft used zgt6 which pyOCD rejects — see ADR-009).
#
# PYOCD_PACK auto-points at the extracted vendor pack using the same
# $(VENDOR) prefix the rest of the Makefile already uses. Override with
# an ABSOLUTE path or `$(HOME)/...`. `~`-prefixed paths are NOT expanded:
# neither GNU make nor POSIX `[ -f "$var" ]` (quoted) expand `~`, and
# make assigns the literal `~/...` to PYOCD_PACK from the command line.
#
# Examples:
#   make flash PYOCD_PROBE=stlink
#   make flash PYOCD_TARGET=cortex_m PYOCD_PROBE=cmsisdap
#   make flash PYOCD_PACK=$(HOME)/packs/Metawells.PM32F407_DFP.PACK
#   make flash PYOCD_PACK=/opt/packs/Metawells.PM32F407_DFP.PACK
PYOCD_PACK   ?= $(VENDOR)/Metawells.PM32F407_DFP.PACK
PYOCD_TARGET ?= pm32f407zgt7
PYOCD_PROBE  ?= jlink

flash: verify-deps $(TARGET).elf
	@if [ ! -f "$(PYOCD_PACK)" ]; then \
	    printf 'ERROR: Metawells DFP not found at %s\n' "$(PYOCD_PACK)"; \
	    printf '       Extract it per CLAUDE.md §5, or override PYOCD_PACK\n'; \
	    printf '       with an absolute path or $$(HOME)/... (~ is not expanded).\n'; \
	    exit 1; \
	fi
	pyocd flash --pack "$(PYOCD_PACK)" --target $(PYOCD_TARGET) --probe $(PYOCD_PROBE) $(TARGET).elf

# flash-jlink — direct Segger JLink.exe path (default; mirrors kws_demo/Makefile).
# Skips pyOCD + Metawells DFP entirely. Validated 2026-05-09 on EDU Mini V2.
# Override JLINK_EXE if installed elsewhere:
#     make flash-jlink JLINK_EXE='/c/Program Files/SEGGER/JLink_V942/JLink.exe'
JLINK_EXE    ?= $(shell command -v JLinkExe 2>/dev/null || \
                       echo "/c/Program Files/SEGGER/JLink/JLink.exe")
JLINK_DEVICE ?= STM32F407ZG
JLINK_SPEED  ?= 1000

flash-jlink: $(TARGET).bin
	@if [ ! -f "$(JLINK_EXE)" ] && ! command -v $(JLINK_EXE) >/dev/null 2>&1; then \
	    printf 'ERROR: J-Link Commander not found at %s\n' "$(JLINK_EXE)"; \
	    printf '  Install from https://www.segger.com/downloads/jlink/ or override JLINK_EXE\n'; \
	    exit 1; \
	fi
	@printf 'h\nloadbin $(TARGET).bin, 0x08000000\nr\ng\nq\n' > flash.jlink
	"$(JLINK_EXE)" -device $(JLINK_DEVICE) -if SWD -speed $(JLINK_SPEED) \
	    -autoconnect 1 -CommandFile flash.jlink
	@rm -f flash.jlink

clean:
	rm -f *.o *.d $(TARGET).elf $(TARGET).bin $(TARGET).map

# Consume GCC-generated dependency files. Every .o compiled with -MMD -MP
# writes a sibling .d that lists the header files that .o depends on;
# `-include` tells make to read them. Without this, the .d files are
# produced but ignored — so editing pm32f4xx_conf.h still wouldn't
# trigger a main.o rebuild. Leading `-` suppresses the "file not found"
# error on the first build, before any .d exists. Issue #38.
-include $(OBJS:.o=.d)
