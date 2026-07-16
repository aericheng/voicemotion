# =============================================================================
# pwm_smoke Makefile — standalone bring-up of the 5-channel Master PWM driver
# =============================================================================
# Builds the smallest firmware that exercises src/controller/bsp/pwm_motor.{c,h}:
#   main.c + pwm_motor.c + bsp_clock.c + vendor system_pm32f4xx.c (PLL).
# No StdPeriph drivers are linked because pwm_motor.c is direct-register.
#
# Build artefacts (gitignored): pwm_smoke.{elf,bin,map}, *.o, *.d
# =============================================================================

TARGET    := pwm_smoke
.DEFAULT_GOAL := all

# Auto-locate Arm GNU Toolchain — same pattern as hello/audio_demo/kws_demo.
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

VENDOR    := $(abspath $(CURDIR)/../../../vendor/PM32F407_pack)
CMSIS_INC := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Include
CORE_INC  := $(VENDOR)/Libraries/CMSIS/CM4/Core
SYSTEM_SRC := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source/system_pm32f4xx.c

BSP_DIR   := $(abspath $(CURDIR)/../bsp)

# -----------------------------------------------------------------------------
# CFLAGS — strict for our code, slightly relaxed for vendor system file.
#
# SYSCLK_SOURCE / SYSCLK_HSE_PLL_FREQ_168MHz are #defined in pm32f4xx_conf.h
# and visible to vendor system_pm32f4xx.c via the transitive include chain
# (system → pm32f4xx.h → conf.h), so no -D needed here.
# -----------------------------------------------------------------------------
CFLAGS    := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
CFLAGS    += -Os -g3 -ffunction-sections -fdata-sections
CFLAGS    += -Wall -Wextra
CFLAGS    += -Wno-unknown-pragmas
CFLAGS    += -DPM32F407xx -DPM32F40_41xxx
CFLAGS    += -I.
CFLAGS    += -I$(BSP_DIR)
CFLAGS    += -I$(CMSIS_INC) -I$(CORE_INC)
CFLAGS    += -MMD -MP

CFLAGS_VENDOR := $(CFLAGS) -Wno-all -Wno-extra -Wno-unused-parameter \
                 -Wno-sign-compare -Wno-implicit-fallthrough -Wno-pointer-sign

LDFLAGS   := -T pm32f407.ld
LDFLAGS   += -Wl,--gc-sections -Wl,-Map=$(TARGET).map
LDFLAGS   += -specs=nano.specs -specs=nosys.specs
LDFLAGS   += -Wl,--print-memory-usage

# -----------------------------------------------------------------------------
# Source lists
# -----------------------------------------------------------------------------
APP_SRCS_C := main.c
APP_SRCS_C += $(BSP_DIR)/pwm_motor.c
APP_SRCS_C += $(BSP_DIR)/bsp_clock.c

APP_SRCS_S := startup_pm32f407.S

VENDOR_SRCS_C := $(SYSTEM_SRC)

OBJS := $(notdir $(APP_SRCS_C:.c=.o)) $(notdir $(APP_SRCS_S:.S=.o)) \
        $(notdir $(VENDOR_SRCS_C:.c=.o))

VPATH := . $(BSP_DIR) $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source

# -----------------------------------------------------------------------------
# Targets
# -----------------------------------------------------------------------------
.PHONY: all compile-check clean help verify-vendor flash-jlink

help:
	@printf 'Targets:\n'
	@printf '  compile-check  — compile our own .c files only (no vendor link)\n'
	@printf '  all            — full build: produces pwm_smoke.{elf,bin}\n'
	@printf '  flash-jlink    — flash via Segger JLink.exe (STM32F407ZG)\n'
	@printf '  clean          — remove all build artefacts\n'

verify-vendor:
	@if [ ! -d "$(VENDOR)" ]; then \
	    printf 'ERROR: vendor extraction missing at %s\n' "$(VENDOR)"; \
	    printf '  Fix (from the repo root):\n'; \
	    printf '    unzip "PM32F407/PM32F407pack包和例程.zip" -d vendor/PM32F407_pack\n'; \
	    printf '  (Or extract from 強茂.7z per memory/reference_vendor_7z.md.)\n'; \
	    exit 1; \
	fi

compile-check: verify-vendor main.o pwm_motor.o bsp_clock.o
	@printf '\n✓ Our own .c files (main + pwm_motor + bsp_clock) compile clean\n'
	@$(SIZE) main.o pwm_motor.o bsp_clock.o

all: verify-vendor $(TARGET).elf $(TARGET).bin size

$(TARGET).elf: $(OBJS) pm32f407.ld
	$(CC) $(CFLAGS) $(OBJS) -o $@ $(LDFLAGS)

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

size: $(TARGET).elf
	$(SIZE) $<

# Application files — strict CFLAGS.
%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

%.o: %.S
	$(CC) $(CFLAGS) -c $< -o $@

# Vendor system file — relaxed CFLAGS.
system_pm32f4xx.o: system_pm32f4xx.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# -----------------------------------------------------------------------------
# Flash (J-Link only — pwm_smoke is a development bring-up, no UART path)
# -----------------------------------------------------------------------------
JLINK_EXE    ?= $(shell command -v JLinkExe 2>/dev/null || \
                       echo "/c/Program Files/SEGGER/JLink/JLink.exe")
JLINK_DEVICE ?= STM32F407ZG
JLINK_SPEED  ?= 1000

flash-jlink: $(TARGET).bin
	@if [ ! -f "$(JLINK_EXE)" ] && ! command -v $(JLINK_EXE) >/dev/null 2>&1; then \
	    printf 'ERROR: J-Link Commander not found at %s\n' "$(JLINK_EXE)"; \
	    exit 1; \
	fi
	@printf 'h\nloadbin $(TARGET).bin, 0x08000000\nr\ng\nq\n' > flash.jlink
	"$(JLINK_EXE)" -device $(JLINK_DEVICE) -if SWD -speed $(JLINK_SPEED) \
	    -autoconnect 1 -CommandFile flash.jlink
	@rm -f flash.jlink

clean:
	rm -f *.o *.d $(TARGET).elf $(TARGET).bin $(TARGET).map

-include $(OBJS:.o=.d)
