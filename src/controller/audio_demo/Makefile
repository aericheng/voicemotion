# =============================================================================
# audio_demo Makefile — M2 milestone (mic capture via WM8978 / I²S2 DMA)
# =============================================================================
# Builds the firmware that proves WM8978 + I²S2 + DMA + ring buffer + 1 ms
# SysTick + 168 MHz clock tree all wired together.
#
# Build artefacts (all gitignored): audio_demo.{elf,bin,map}, *.o, *.d
# =============================================================================

TARGET    := audio_demo
.DEFAULT_GOAL := all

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

# -----------------------------------------------------------------------------
# Vendor pack root (gitignored; see CLAUDE.md §5 + ../hello/Makefile for the
# canonical-vs-local-drift fallback). audio_demo only ever runs out of the
# repo root layout, so we don't need the firstword fallback that hello uses.
# -----------------------------------------------------------------------------
VENDOR    := $(abspath $(CURDIR)/../../../vendor/PM32F407_pack)

CMSIS_INC := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Include
CORE_INC  := $(VENDOR)/Libraries/CMSIS/CM4/Core
STDPERIPH_INC := $(VENDOR)/Libraries/PM32F4xx_StdPeriphDriver/inc
STDPERIPH_SRC := $(VENDOR)/Libraries/PM32F4xx_StdPeriphDriver/src
WM8978_DIR    := $(VENDOR)/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978

BSP_DIR   := $(abspath $(CURDIR)/../bsp)

# -----------------------------------------------------------------------------
# CFLAGS
#
# `-DSYSCLK_HSE_PLL_FREQ_168MHz=...` and `-DSYSCLK_SOURCE=...` are the tags
# vendor system_pm32f4xx.c keys on to pick `SetSysClockTo168_HSE_PLL`.
# (Mirrored in pm32f4xx_conf.h so any TU that includes pm32f4xx.h sees them
#  even without the -D, but kept here for explicit single-source-of-truth.)
#
# `-DUSE_STDPERIPH_DRIVER` enables the StdPeriph header-includes inside
# `pm32f4xx.h`. Without it the StdPeriph headers we transitively pull in via
# pm32f4xx_conf.h would compile, but `pm32f4xx.h`'s own check is silent.
# -----------------------------------------------------------------------------
CFLAGS    := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
CFLAGS    += -Os -g3 -ffunction-sections -fdata-sections
CFLAGS    += -Wall -Wextra
CFLAGS    += -Wno-unknown-pragmas
CFLAGS    += -DPM32F407xx -DPM32F40_41xxx -DUSE_STDPERIPH_DRIVER
# SYSCLK_SOURCE + SYSCLK_HSE_PLL_FREQ_168MHz are defined in pm32f4xx_conf.h
# (single source of truth). pm32f4xx.h pulls conf.h in transitively, so any
# TU that includes pm32f4xx.h sees them — no need to repeat as -D.
CFLAGS    += -I.
CFLAGS    += -I$(BSP_DIR)
CFLAGS    += -I$(CMSIS_INC) -I$(CORE_INC)
CFLAGS    += -I$(STDPERIPH_INC)
CFLAGS    += -I$(WM8978_DIR)
CFLAGS    += -MMD -MP

# Vendor sources warn at -Wextra (unused params, sign comparisons, etc.).
# Compile them with the same base flags but downgrade to non-fatal warnings —
# we don't want vendor noise blocking our smoke build.
CFLAGS_VENDOR := $(CFLAGS) -Wno-all -Wno-extra -Wno-unused-parameter \
                 -Wno-sign-compare -Wno-implicit-fallthrough -Wno-pointer-sign

LDFLAGS   := -T pm32f407.ld
LDFLAGS   += -Wl,--gc-sections -Wl,-Map=$(TARGET).map
LDFLAGS   += -specs=nano.specs -specs=nosys.specs
LDFLAGS   += -Wl,--print-memory-usage

# -----------------------------------------------------------------------------
# Source lists
# -----------------------------------------------------------------------------

# Our application + BSP — strict warnings.
APP_SRCS_C := main.c
APP_SRCS_C += $(BSP_DIR)/audio_capture.c
APP_SRCS_C += $(BSP_DIR)/bsp_clock.c

# Startup is shared with hello/.
APP_SRCS_S := startup_pm32f407.S

# Vendor StdPeriph drivers we actually need. SPI driver also covers I²S
# because they share the peripheral. misc.c provides NVIC_Init / priority
# group helpers used by the I²S DMA setup path.
VENDOR_SRCS_C := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source/system_pm32f4xx.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_rcc.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_gpio.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_i2c.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_spi.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_dma.c
VENDOR_SRCS_C += $(STDPERIPH_SRC)/pm32f4xx_misc.c
VENDOR_SRCS_C += $(WM8978_DIR)/bsp_wm8978.c

OBJS := $(notdir $(APP_SRCS_C:.c=.o)) $(notdir $(APP_SRCS_S:.S=.o)) \
        $(notdir $(VENDOR_SRCS_C:.c=.o))

# Tell make where to find sources whose .o lives in $(CURDIR).
VPATH := . $(BSP_DIR) $(STDPERIPH_SRC) $(WM8978_DIR) \
         $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source

# -----------------------------------------------------------------------------
# Targets
# -----------------------------------------------------------------------------
.PHONY: all compile-check clean help verify-vendor

help:
	@printf 'Targets:\n'
	@printf '  compile-check  — compile our own .c files only (no vendor link)\n'
	@printf '  all            — full build: produces audio_demo.{elf,bin}\n'
	@printf '  clean          — remove all build artefacts\n'

verify-vendor:
	@if [ ! -d "$(VENDOR)" ]; then \
	    printf 'ERROR: vendor extraction missing at %s\n' "$(VENDOR)"; \
	    printf '  Fix (from the repo root):\n'; \
	    printf '    unzip "PM32F407/PM32F407pack包和例程.zip" -d vendor/PM32F407_pack\n'; \
	    printf '  (Or extract from 強茂.7z per memory/reference_vendor_7z.md.)\n'; \
	    exit 1; \
	fi
	@if [ ! -f "$(WM8978_DIR)/bsp_wm8978.c" ]; then \
	    printf 'ERROR: WM8978 BSP missing at %s\n' "$(WM8978_DIR)/bsp_wm8978.c"; \
	    printf '  This file ships inside the PM32F407 vendor pack — re-extract.\n'; \
	    exit 1; \
	fi

compile-check: verify-vendor main.o audio_capture.o bsp_clock.o
	@printf '\n✓ Our own .c files (main + bsp) compile clean against vendor headers\n'
	@printf '  object sizes:\n'
	@$(SIZE) main.o audio_capture.o bsp_clock.o

all: verify-vendor $(TARGET).elf $(TARGET).bin size

$(TARGET).elf: $(OBJS) pm32f407.ld
	$(CC) $(CFLAGS) $(OBJS) -o $@ $(LDFLAGS)

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

size: $(TARGET).elf
	$(SIZE) $<

# Default rule: our own application files, strict CFLAGS.
%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

%.o: %.S
	$(CC) $(CFLAGS) -c $< -o $@

# Vendor files — relaxed CFLAGS to keep vendor warnings non-fatal.
# Each rule is anchored on the .o name so VPATH still finds the source.
system_pm32f4xx.o: system_pm32f4xx.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_rcc.o: pm32f4xx_rcc.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_gpio.o: pm32f4xx_gpio.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_i2c.o: pm32f4xx_i2c.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_spi.o: pm32f4xx_spi.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_dma.o: pm32f4xx_dma.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

pm32f4xx_misc.o: pm32f4xx_misc.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# bsp_wm8978.c has GBK comments. We do NOT pass -finput-charset=GBK
# because GCC then applies the same conversion to every transitively
# included header (pm32f4xx.h, our pm32f4xx_conf.h, etc.) and chokes
# on any UTF-8 byte sequence in those that isn't valid GBK — cascading
# undeclared-identifier errors that mask the real link state.
#
# Instead let GCC default to UTF-8 for headers; the GBK comments in
# bsp_wm8978.c are only inside `/* ... */` so the parser tokenises
# them as a single comment block whose payload is never decoded —
# multi-byte sequences pass through. Identifiers are ASCII.
bsp_wm8978.o: bsp_wm8978.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

clean:
	rm -f *.o *.d $(TARGET).elf $(TARGET).bin $(TARGET).map

-include $(OBJS:.o=.d)
