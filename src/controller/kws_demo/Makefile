# =============================================================================
# kws_demo Makefile — M3 milestone (PCM -> MFCC -> TFLM -> label).
# =============================================================================
# Builds on audio_demo's pattern, adds MFCC + TFLM + CMSIS-DSP. Sources
# split into three groups by warning policy and language:
#
#   APP     — our code, strict warnings, C11
#   VENDOR  — vendor StdPeriph + bsp_wm8978 + system, relaxed warnings, C11
#   TFLM    — TFLM .cc files, relaxed warnings, gnu++17 with no-exceptions
#
# Linker driver is `arm-none-eabi-g++` so libstdc++_nano + libsupc++_nano
# get pulled in automatically — TFLM uses placement-new and a couple of
# C++ runtime helpers.
# =============================================================================

TARGET := kws_demo
.DEFAULT_GOAL := all

# Toolchain auto-detect (mirrors hello/Makefile).
ARM_TOOLCHAIN_BIN := /opt/arm-gnu-toolchain-15.2/bin
ifeq ($(shell command -v arm-none-eabi-gcc 2>/dev/null),)
  ifneq ($(wildcard $(ARM_TOOLCHAIN_BIN)/arm-none-eabi-gcc),)
    export PATH := $(ARM_TOOLCHAIN_BIN):$(PATH)
  endif
endif

CROSS   := arm-none-eabi-
CC      := $(CROSS)gcc
CXX     := $(CROSS)g++
OBJCOPY := $(CROSS)objcopy
SIZE    := $(CROSS)size

# -----------------------------------------------------------------------------
# Repo-relative paths
# -----------------------------------------------------------------------------
REPO          := $(abspath $(CURDIR)/../../..)
VENDOR        := $(REPO)/vendor/PM32F407_pack
CMSIS_INC     := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Include
CORE_INC      := $(VENDOR)/Libraries/CMSIS/CM4/Core
STDPERIPH_INC := $(VENDOR)/Libraries/PM32F4xx_StdPeriphDriver/inc
STDPERIPH_SRC := $(VENDOR)/Libraries/PM32F4xx_StdPeriphDriver/src
WM8978_DIR    := $(VENDOR)/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978
SYSTEM_SRC    := $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source/system_pm32f4xx.c

CMSIS_DSP     := $(REPO)/vendor/CMSIS-DSP
CMSIS_NN      := $(REPO)/vendor/CMSIS-NN
TFLM          := $(REPO)/vendor/tflite-micro
SEGGER_RTT    := $(REPO)/third_party/SEGGER_RTT

BSP_DIR       := $(REPO)/src/controller/bsp
AI_DIR        := $(REPO)/src/controller/ai
LOGIC_DIR     := $(REPO)/src/controller/logic
MODEL_DIR     := $(REPO)/src/ml/models

# -----------------------------------------------------------------------------
# Common compile flags (all languages)
# -----------------------------------------------------------------------------
CPU_FLAGS   := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
OPT_FLAGS   := -O2 -g3 -ffunction-sections -fdata-sections
DEFS        := -DPM32F407xx -DPM32F40_41xxx -DUSE_STDPERIPH_DRIVER \
               -DTF_LITE_STATIC_MEMORY -DTF_LITE_DISABLE_X86_NEON \
               -DCMSIS_NN

# Search paths — applied to all sources. Listed widest-first so an app
# header doesn't accidentally shadow a vendor one.
CPPFLAGS := \
    -I. \
    -I$(BSP_DIR) \
    -I$(AI_DIR) \
    -I$(LOGIC_DIR) \
    -I$(CMSIS_DSP)/Include \
    -I$(CMSIS_DSP)/PrivateInclude \
    -I$(CMSIS_INC) -I$(CORE_INC) \
    -I$(STDPERIPH_INC) \
    -I$(WM8978_DIR) \
    -I$(TFLM) \
    -I$(REPO)/vendor/flatbuffers/include \
    -I$(REPO)/vendor/gemmlowp \
    -I$(REPO)/vendor/ruy \
    -I$(TFLM)/third_party/kissfft \
    -I$(SEGGER_RTT) \
    -I$(CMSIS_NN) \
    -I$(CMSIS_NN)/Include

# CMSIS-DSP/Include MUST come before vendor PM32F407_pack/...CM4/Core/
# because both ship an `arm_math.h`. The vendor pack's copy is missing
# `__INLINE` etc. that CMSIS-DSP's transform sources (which we compile
# from CMSIS-DSP/Source) expect — putting the standalone CMSIS-DSP
# header first ensures both consumers see the same definitions.

# -----------------------------------------------------------------------------
# Strict CFLAGS for OUR code (app, BSP, AI, logic)
# -----------------------------------------------------------------------------
CFLAGS_APP := $(CPU_FLAGS) $(OPT_FLAGS) $(DEFS) $(CPPFLAGS) \
              -Wall -Wextra -Wno-unknown-pragmas -std=c11 \
              -MMD -MP

# Relaxed CFLAGS for vendor C
CFLAGS_VENDOR := $(CPU_FLAGS) $(OPT_FLAGS) $(DEFS) $(CPPFLAGS) \
                 -Wno-all -Wno-extra -Wno-unused-parameter \
                 -Wno-sign-compare -Wno-implicit-fallthrough \
                 -Wno-pointer-sign -Wno-unused-but-set-variable \
                 -std=c11 -MMD -MP

# -----------------------------------------------------------------------------
# CXXFLAGS for TFLM (.cc files)
# -----------------------------------------------------------------------------
# TFLM is C++17. Disable exceptions / RTTI / static-init thread safety —
# embedded targets don't have a sensible runtime for any of those.
CXXFLAGS_TFLM := $(CPU_FLAGS) $(OPT_FLAGS) $(DEFS) $(CPPFLAGS) \
                 -std=gnu++17 -fno-exceptions -fno-rtti \
                 -fno-threadsafe-statics -fno-use-cxa-atexit \
                 -Wno-all -Wno-extra -Wno-unused-parameter \
                 -Wno-sign-compare -Wno-implicit-fallthrough \
                 -MMD -MP

# Our own .cc (tflm_wrapper.cc) — strict-ish but still no exceptions/RTTI.
CXXFLAGS_APP := $(CPU_FLAGS) $(OPT_FLAGS) $(DEFS) $(CPPFLAGS) \
                -std=gnu++17 -fno-exceptions -fno-rtti \
                -fno-threadsafe-statics -fno-use-cxa-atexit \
                -Wall -Wextra -Wno-unknown-pragmas \
                -MMD -MP

# -----------------------------------------------------------------------------
# LDFLAGS — driver is g++ so libstdc++_nano resolves automatically
# -----------------------------------------------------------------------------
LDFLAGS := $(CPU_FLAGS) \
           -T pm32f407.ld \
           -Wl,--gc-sections -Wl,-Map=$(TARGET).map \
           -specs=nano.specs -specs=nosys.specs \
           -Wl,--print-memory-usage

# -----------------------------------------------------------------------------
# Source lists
# -----------------------------------------------------------------------------

APP_C := main.c \
         $(BSP_DIR)/audio_capture.c \
         $(BSP_DIR)/bsp_clock.c \
         $(BSP_DIR)/pwm_motor.c \
         $(AI_DIR)/mfcc.c \
         $(AI_DIR)/kws_engine.c \
         $(LOGIC_DIR)/confidence.c \
         $(LOGIC_DIR)/hand_control.c \
         $(LOGIC_DIR)/finger_motion.c \
         $(MODEL_DIR)/model_kws.c

APP_S := startup_pm32f407.S

APP_CXX := $(AI_DIR)/tflm_wrapper.cc

VENDOR_C := $(SYSTEM_SRC) \
            $(STDPERIPH_SRC)/pm32f4xx_rcc.c \
            $(STDPERIPH_SRC)/pm32f4xx_gpio.c \
            $(STDPERIPH_SRC)/pm32f4xx_i2c.c \
            $(STDPERIPH_SRC)/pm32f4xx_spi.c \
            $(STDPERIPH_SRC)/pm32f4xx_dma.c \
            $(STDPERIPH_SRC)/pm32f4xx_misc.c \
            $(WM8978_DIR)/bsp_wm8978.c \
            $(SEGGER_RTT)/SEGGER_RTT.c

CMSIS_DSP_C := \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_rfft_fast_f32.c \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_rfft_fast_init_f32.c \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_cfft_f32.c \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_cfft_init_f32.c \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_cfft_radix8_f32.c \
    $(CMSIS_DSP)/Source/TransformFunctions/arm_bitreversal2.c \
    $(CMSIS_DSP)/Source/CommonTables/arm_common_tables.c \
    $(CMSIS_DSP)/Source/CommonTables/arm_const_structs.c

# TFLM source list — adopted from upstream's own sources.inc strategy
# (find + filter), so we automatically follow any path refactors that
# happen on the pinned TFLM commit. Filters mirror MICROLITE_TEST_SRCS
# + MICROLITE_BENCHMARK_SRCS exclusions plus the obvious example /
# tooling subtrees we don't want to compile.
#
# Rationale: a hand-curated list (the previous version of this rule)
# went stale within months of writing because TFLM regularly moves
# files around (e.g. `tensorflow/lite/c/common.cc` ->
# `tensorflow/lite/core/c/common.cc`). The find pattern below tracks
# upstream automatically; linker --gc-sections drops the ~85% of
# kernels that aren't registered by tflm_wrapper.cc's MicroMutableOpResolver.
TFLM_CXX := $(shell find $(TFLM)/tensorflow -name "*.cc" \
    -not -name "*_test.cc" \
    -not -name "*_benchmark.cc" \
    -not -name "*benchmark*.cc" \
    -not -name "*_test_util*.cc" \
    -not -name "fake_micro_context.cc" \
    -not -path "*/experimental/*" \
    -not -path "*/examples/*" \
    -not -path "*/benchmarks/*" \
    -not -path "*/testing/*" \
    -not -path "*/tools/*" \
    -not -path "*/arc_custom/*" \
    -not -path "*/arc_emsdp/*" \
    -not -path "*/arc_mli/*" \
    -not -path "*/bluepill/*" \
    -not -path "*/ceva/*" \
    -not -path "*/chre/*" \
    -not -path "*/cortex_m_corstone_300/*" \
    -not -path "*/cortex_m_generic/*" \
    -not -path "*/ethos_u/*" \
    -not -path "*/hexagon/*" \
    -not -path "*/xtensa/*" \
    -not -path "*/riscv32_generic/*" \
    -not -path "*/test_data_generation/*" \
    -not -path "*/testdata/*" \
    -not -path "*/compression/*" \
    -not -path "*/integration_tests/*" \
    -not -path "*/python/*" \
    -not -path "*/signal/*" \
    -not -path "*/profiler/*" \
    -not -path "*/calibration/*" \
    -not -path "*/optimization/*" \
    -not -path "*/test_helpers/*" \
    -not -name "tflite_size_test*.cc" \
    2>/dev/null)

# CMSIS-NN integration (Phase 8 H4 — M3.5 milestone, 2026-05-09):
# When enabled, TFLM uses cmsis_nn-accelerated kernels which override the
# reference variants of the same op (same TfLiteRegistration symbol).
# Linker errors on duplicate symbols if both are compiled, so we must
# exclude the 14 reference kernels that have cmsis_nn replacements.
TFLM_CXX := $(filter-out \
    $(TFLM)/tensorflow/lite/micro/kernels/add.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/batch_matmul.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/conv.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/depthwise_conv.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/fully_connected.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/maximum_minimum.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/mul.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/pad.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/pooling.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/softmax.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/svdf.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/transpose.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/transpose_conv.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/unidirectional_sequence_lstm.cc \
    , $(TFLM_CXX))

# CMSIS-NN sources — all 13 function-group dirs. Linker --gc-sections
# drops unused kernels at link time (we typically use < 30 % of these).
CMSIS_NN_C := $(shell find $(CMSIS_NN)/Source -name "*.c" 2>/dev/null)

# -----------------------------------------------------------------------------
# Object files
# -----------------------------------------------------------------------------
BUILD := build
$(shell mkdir -p $(BUILD))

# Each source flattens to BUILD/<basename>.o. Vendor + TFLM source paths
# overlap (e.g. multiple kernel_util.cc) so we hash by directory prefix.
define OBJ_NAME
$(BUILD)/$(subst /,_,$(patsubst $(REPO)/%,%,$(basename $(1)))).o
endef

APP_OBJS       := $(foreach s,$(APP_C),$(call OBJ_NAME,$(s)))
APP_S_OBJS     := $(APP_S:.S=.o)
APP_CXX_OBJS   := $(foreach s,$(APP_CXX),$(call OBJ_NAME,$(s)))
VENDOR_OBJS    := $(foreach s,$(VENDOR_C),$(call OBJ_NAME,$(s)))
CMSIS_DSP_OBJS := $(foreach s,$(CMSIS_DSP_C),$(call OBJ_NAME,$(s)))
CMSIS_NN_OBJS  := $(foreach s,$(CMSIS_NN_C),$(call OBJ_NAME,$(s)))
TFLM_OBJS      := $(foreach s,$(TFLM_CXX),$(call OBJ_NAME,$(s)))

ALL_OBJS := $(APP_OBJS) $(APP_S_OBJS) $(APP_CXX_OBJS) \
            $(VENDOR_OBJS) $(CMSIS_DSP_OBJS) $(CMSIS_NN_OBJS) $(TFLM_OBJS)

# -----------------------------------------------------------------------------
# Targets
# -----------------------------------------------------------------------------
.PHONY: all compile-check clean help verify-vendor verify-tflm verify-cmsis \
        flash-jlink flash-jlink-halt flash-uart print-reset-vector

help:
	@printf 'Targets:\n'
	@printf '  compile-check     — compile main.c + AI sources only (no vendor link)\n'
	@printf '  all               — full build: produces kws_demo.{elf,bin}\n'
	@printf '  flash-jlink       — flash via J-Link Commander, reset+go (STM32F407ZG) [default]\n'
	@printf '  flash-jlink-halt  — flash + SetPC dynamically extracted from .elf + WriteReg MSP + go\n'
	@printf '                      (for boards stuck booting BootROM via BOOT0=HIGH; bypasses\n'
	@printf '                      reset-vector-load entirely so DTR/RTS-latched BOOT0 is irrelevant)\n'
	@printf '  flash-uart        — flash via PM32F407 EVB CH340C UART, 9600 baud + manual BOOT0 (fallback)\n'
	@printf '  print-reset-vector — print current Reset_Handler address (for manual SetPC debug)\n'
	@printf '  clean             — rm -rf build/\n'

# -----------------------------------------------------------------------------
# Flash targets — both validated 2026-04-25 by the team's
# pm32f407-hk32-swd-flasher project (separate repo). The recipes below mirror
# the proven sequences from that project's tools/jlink/deploy.jlink and the
# stm32flash invocation in its README. Use whichever you have hardware for.
# -----------------------------------------------------------------------------

# JLINK_EXE — auto-detect Segger's J-Link Commander. Override on the command
# line if your install location is non-standard:
#     make flash-jlink JLINK_EXE='/c/somewhere/JLink.exe'
JLINK_EXE ?= $(shell command -v JLinkExe 2>/dev/null || \
                    echo "/c/Program Files/SEGGER/JLink/JLink.exe")

# Device profile: STM32F407ZG (NOT pm32f407zgt7 — Segger doesn't carry the
# Metawells DFP, and PM32F407 is bit-compatible with STM32F407 at the SWD
# layer per the flasher project's bring-up notes). Speed 1000 kHz is what
# the flasher project validated.
JLINK_DEVICE ?= STM32F407ZG
JLINK_SPEED  ?= 1000

# stm32flash COM port for option B (UART via CH340C). Override:
#     make flash-uart STM32FLASH_PORT=COM5
STM32FLASH_PORT ?= COM3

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

# print-reset-vector — emit the current Reset_Handler address as a 0x... hex
# string. Useful when manually crafting a J-Link script that needs SetPC to
# bypass BOOT0=HIGH-stuck-in-BootROM (see flash-jlink-halt below for the
# automated version). Reset_Handler moves every time the prefix of .text
# changes (even adding 16 bytes of new code in main.c can shift it), so
# never hard-code the address — always re-extract via this target.
print-reset-vector: $(TARGET).elf
	@$(CROSS)nm $(TARGET).elf | awk '/ [TtWw] Reset_Handler$$/{printf "0x%s\n", $$1}'

# flash-jlink-halt — same as flash-jlink, but instead of `r` (which goes
# through the chip's reset vector), we explicitly:
#   1. halt
#   2. loadbin to 0x08000000
#   3. SetPC <Reset_Handler from $(TARGET).elf>     ← dynamically extracted
#   4. WriteReg MSP 0x20030000                       ← _estack from pm32f407.ld
#   5. g (run)
#
# Why this exists: on this EVB the J-Link "auto-update probe firmware on
# first connect" combined with stm32duino-style DTR-toggling has been known
# to leave the chip stuck in BootROM (BOOT0 latched high, even after Reset).
# `r` re-enters BootROM each time. SetPC bypasses the entire reset path —
# the chip just starts executing user code from the supplied PC, regardless
# of BOOT0 state.
#
# Reset_Handler address is hot-extracted from the freshly-built .elf, so
# this never goes stale even if main.c grows by N bytes between flashes.
# Compare: jlink_scripts/force_user_code.jlink hard-codes one specific
# address that rots on every rebuild; if you find yourself re-pointing it
# manually each cycle, switch to this target.
flash-jlink-halt: $(TARGET).bin $(TARGET).elf
	@if [ ! -f "$(JLINK_EXE)" ] && ! command -v $(JLINK_EXE) >/dev/null 2>&1; then \
	    printf 'ERROR: J-Link Commander not found at %s\n' "$(JLINK_EXE)"; \
	    exit 1; \
	fi
	@RV=$$($(CROSS)nm $(TARGET).elf | awk '/ [TtWw] Reset_Handler$$/{print $$1}'); \
	if [ -z "$$RV" ]; then \
	    printf 'ERROR: Reset_Handler symbol not found in $(TARGET).elf\n'; \
	    printf '  Build may be incomplete. Try: make clean && make all\n'; \
	    exit 1; \
	fi; \
	printf 'Reset_Handler @ 0x%s — generating flash_halt.jlink\n' "$$RV"; \
	printf 'h\nloadbin $(TARGET).bin, 0x08000000\nSetPC 0x%s\ng\nq\n' "$$RV" > flash_halt.jlink
	@# MSP intentionally NOT written here — startup_pm32f407.S:60 sets sp from
	@# _estack as the first thing Reset_Handler does, so an explicit J-Link
	@# WReg MSP would be redundant. (The earlier `WriteReg MSP 0x...` form was
	@# wrong J-Link Commander syntax anyway — `Unknown command` on JLink V9.42.)
	"$(JLINK_EXE)" -device $(JLINK_DEVICE) -if SWD -speed $(JLINK_SPEED) \
	    -autoconnect 1 -CommandFile flash_halt.jlink
	@rm -f flash_halt.jlink

flash-uart: $(TARGET).bin
	@if ! command -v stm32flash >/dev/null 2>&1; then \
	    printf 'ERROR: stm32flash not on PATH\n'; \
	    printf '  Install per https://stm32flash.sourceforge.net/ or use flash-jlink\n'; \
	    exit 1; \
	fi
	@printf '\n========================================================================\n'
	@printf 'BEFORE running this:\n'
	@printf '  1. J80 + J81 jumpers populated (CH340 <-> USART1, sheet 7)\n'
	@printf '  2. usbipd unattach the CH340 from WSL if attached\n'
	@printf '  3. Manually enter BootROM (auto-ISP DOES NOT WORK on this EVB):\n'
	@printf '       a. Power on EVB\n'
	@printf '       b. Press and hold BOOT0 button (team calls it "U1" — silk\n'
	@printf '          U1 is a 5V switch IC, the BOOT0 button is a separate key)\n'
	@printf '       c. While holding BOOT0, press SW2 (RESET) once\n'
	@printf '       d. Release SW2 first, then ~0.5s later release BOOT0\n'
	@printf 'This recipe + the auto-ISP timeout root cause are documented in\n'
	@printf 'docs/05_toolchain/flash_master_recipe.md path 2 (the team-validated\n'
	@printf 'route after empirically discovering DTR/RTS polarity mismatch).\n'
	@printf '========================================================================\n\n'
	stm32flash -b 9600 -w $(TARGET).bin -v -g 0x0 $(STM32FLASH_PORT)

verify-vendor:
	@if [ ! -d "$(VENDOR)" ]; then \
	    printf 'ERROR: vendor pack missing at %s\n' "$(VENDOR)"; \
	    printf '  Extract from 強茂.7z per memory/reference_vendor_7z.md\n'; \
	    exit 1; \
	fi

verify-cmsis:
	@if [ ! -f "$(CMSIS_DSP)/Source/TransformFunctions/arm_rfft_fast_f32.c" ]; then \
	    printf 'ERROR: CMSIS-DSP missing at %s\n' "$(CMSIS_DSP)"; \
	    printf '  Re-clone per docs/05_toolchain/external_deps.md\n'; \
	    exit 1; \
	fi

verify-tflm:
	@if [ ! -f "$(TFLM)/tensorflow/lite/micro/micro_interpreter.cc" ]; then \
	    printf 'ERROR: tflite-micro missing at %s\n' "$(TFLM)"; \
	    printf '  Re-clone per docs/05_toolchain/external_deps.md\n'; \
	    exit 1; \
	fi

verify-cmsis-nn:
	@if [ ! -f "$(CMSIS_NN)/Include/arm_nnfunctions.h" ]; then \
	    printf 'ERROR: CMSIS-NN missing at %s\n' "$(CMSIS_NN)"; \
	    printf '  Re-clone per docs/05_toolchain/external_deps.md\n'; \
	    exit 1; \
	fi

verify-deps: verify-vendor verify-cmsis verify-cmsis-nn verify-tflm

compile-check: verify-deps $(APP_OBJS) $(APP_CXX_OBJS)
	@printf '\n[compile-check] Our own sources + CMSIS-DSP + TFLM headers all parse clean\n'
	@$(SIZE) $(APP_OBJS) $(APP_CXX_OBJS) | tail -10

all: verify-deps $(TARGET).elf $(TARGET).bin size

$(TARGET).elf: $(ALL_OBJS) pm32f407.ld
	$(CXX) $(LDFLAGS) $(ALL_OBJS) -o $@

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

size: $(TARGET).elf
	$(SIZE) $<

# -----------------------------------------------------------------------------
# Pattern rules
# -----------------------------------------------------------------------------

# Our app C — strict warnings.
$(BUILD)/main.o: main.c
	$(CC) $(CFLAGS_APP) -c $< -o $@

$(BUILD)/src_controller_bsp_audio_capture.o: $(BSP_DIR)/audio_capture.c
	$(CC) $(CFLAGS_APP) -c $< -o $@
$(BUILD)/src_controller_bsp_bsp_clock.o: $(BSP_DIR)/bsp_clock.c
	$(CC) $(CFLAGS_APP) -c $< -o $@
$(BUILD)/src_controller_bsp_pwm_motor.o: $(BSP_DIR)/pwm_motor.c
	$(CC) $(CFLAGS_APP) -c $< -o $@

$(BUILD)/src_controller_ai_mfcc.o: $(AI_DIR)/mfcc.c
	$(CC) $(CFLAGS_APP) -c $< -o $@
$(BUILD)/src_controller_ai_kws_engine.o: $(AI_DIR)/kws_engine.c
	$(CC) $(CFLAGS_APP) -c $< -o $@

$(BUILD)/src_controller_logic_confidence.o: $(LOGIC_DIR)/confidence.c
	$(CC) $(CFLAGS_APP) -c $< -o $@
$(BUILD)/src_controller_logic_hand_control.o: $(LOGIC_DIR)/hand_control.c
	$(CC) $(CFLAGS_APP) -c $< -o $@
$(BUILD)/src_controller_logic_finger_motion.o: $(LOGIC_DIR)/finger_motion.c
	$(CC) $(CFLAGS_APP) -c $< -o $@

# model_kws.c is generated; relaxed (it's a 130 KB byte array,
# zero warnings from us is reasonable but vendor-style relaxed is safer).
$(BUILD)/src_ml_models_model_kws.o: $(MODEL_DIR)/model_kws.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# Our app C++.
$(BUILD)/src_controller_ai_tflm_wrapper.o: $(AI_DIR)/tflm_wrapper.cc
	$(CXX) $(CXXFLAGS_APP) -c $< -o $@

# startup .S
startup_pm32f407.o: startup_pm32f407.S
	$(CC) $(CFLAGS_APP) -c $< -o $@

# Vendor C — pattern rules so the OBJ_NAME prefixes match. The naming
# scheme (path / -> _, leading 'vendor_PM32F407_pack_' kept) means each
# vendor sub-tree gets one rule each.
$(BUILD)/vendor_PM32F407_pack_Libraries_CMSIS_PM32F4xx_Source_%.o: $(VENDOR)/Libraries/CMSIS/PM32F4xx/Source/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

$(BUILD)/vendor_PM32F407_pack_Libraries_PM32F4xx_StdPeriphDriver_src_%.o: $(STDPERIPH_SRC)/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

$(BUILD)/vendor_PM32F407_pack_Projects_Board_PM32F407ZGT6_EVAL_Examples_I2S_I2S_Audio_wm8978_%.o: $(WM8978_DIR)/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# SEGGER RTT — vendor (relaxed warnings, SEGGER's style triggers many of ours).
$(BUILD)/third_party_SEGGER_RTT_%.o: $(SEGGER_RTT)/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# CMSIS-DSP C — pattern rule because the names are predictable.
$(BUILD)/vendor_CMSIS-DSP_Source_TransformFunctions_%.o: $(CMSIS_DSP)/Source/TransformFunctions/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@
$(BUILD)/vendor_CMSIS-DSP_Source_CommonTables_%.o: $(CMSIS_DSP)/Source/CommonTables/%.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@

# CMSIS-NN C — driven by find, so use $(eval) recipe per-source like TFLM.
define CMSIS_NN_OBJ_RULE
$(call OBJ_NAME,$(1)): $(1)
	$$(CC) $$(CFLAGS_VENDOR) -c $$< -o $$@
endef
$(foreach src,$(CMSIS_NN_C),$(eval $(call CMSIS_NN_OBJ_RULE,$(src))))

# TFLM — single recipe applied per source via $(eval). Lets the find-
# based TFLM_CXX above handle arbitrary subdir layouts without us
# enumerating each here.
define TFLM_OBJ_RULE
$(call OBJ_NAME,$(1)): $(1)
	$$(CXX) $$(CXXFLAGS_TFLM) -c $$< -o $$@
endef
$(foreach src,$(TFLM_CXX),$(eval $(call TFLM_OBJ_RULE,$(src))))

clean:
	rm -rf $(BUILD) $(TARGET).elf $(TARGET).bin $(TARGET).map *.o *.d

-include $(ALL_OBJS:.o=.d)
