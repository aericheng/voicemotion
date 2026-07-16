# WM8978 / I²S2 BSP — porting notes

For M2 (WM8978 collect-audio loopback) and onwards.

## Strategy: don't copy the vendor BSP — link to it

`vendor/PM32F407_pack/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978/`
contains `bsp_wm8978.c` (1316 lines) + `bsp_wm8978.h`. Audit:

| Concern | Status |
|---|---|
| ARMCC pragmas (`#pragma anon_unions` etc) | **None found** — `__IO` is the only ARMCC-ism, but it's standard CMSIS (`#define __IO volatile`), GCC-compatible |
| GBK-encoded comments | Yes — `file` reports ISO-8859, comments are mojibake |
| Static-vs-extern visibility | Clean — internal helpers `static`, public APIs extern |
| Function-pointer hooks | `I2S_DMA_TX_Callback` + `I2S_DMA_RX_Callback` extern, set by app |
| RX path completeness | Full — `I2Sxext_RX_DMA_Init` is a complete circular DMA double-buffer with TC IRQ |

So: **add the vendor file to the firmware Makefile's source list directly.**
Don't fork it into `src/controller/bsp/` — every fork is a maintenance
liability, and there are zero ARMCC quirks to fix.

### Firmware Makefile delta (post-Phase-8)

```make
VENDOR := vendor/PM32F407_pack
WM8978_DIR := $(VENDOR)/Projects/Board_PM32F407ZGT6_EVAL_Examples/I2S/I2S_Audio/wm8978

C_SOURCES += $(WM8978_DIR)/bsp_wm8978.c
C_INCLUDES += -I$(WM8978_DIR)

# StdPeriph drivers it pulls in (already needed for any I²S work):
STDPERIPH := $(VENDOR)/Libraries/PM32F4xx_StdPeriphDriver
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_i2c.c
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_i2s.c
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_spi.c
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_dma.c
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_rcc.c
C_SOURCES += $(STDPERIPH)/src/pm32f4xx_gpio.c
C_SOURCES += $(STDPERIPH)/src/misc.c   # NVIC_Init lives here
C_INCLUDES += -I$(STDPERIPH)/inc

# GCC reads UTF-8 by default; vendor source has GBK comments. Don't
# pass -finput-charset=GBK — it propagates to every transitively
# included header (pm32f4xx.h, pm32f4xx_conf.h, ...) and chokes on
# any UTF-8 byte sequence in those that isn't valid GBK, masking the
# real link state with cascading undeclared-identifier errors.
#
# The default UTF-8 path works for vendor BSP because GBK comments
# only appear inside /* ... */ blocks that the C lexer tokenises
# without decoding the payload. Multi-byte sequences pass through
# the comment lexer unharmed; identifiers are pure ASCII.
CFLAGS_VENDOR := $(CFLAGS) -Wno-all -Wno-extra -Wno-unused-parameter \
                 -Wno-sign-compare -Wno-implicit-fallthrough \
                 -Wno-pointer-sign
$(BUILD)/bsp_wm8978.o: $(WM8978_DIR)/bsp_wm8978.c
	$(CC) $(CFLAGS_VENDOR) -c $< -o $@
```

(The `-Wno-*` flags above are vendor-noise suppressors, not encoding
fixes — vendor code triggers `-Wextra` warnings that would otherwise
block the build under our `-Werror`-style policy.)

## What lives in `audio_capture.{h,c}` (this directory)

The thin layer between the vendor BSP and the KWS engine. Implements
exactly the SDD §6.1 contract:

| API | Action |
|---|---|
| `audio_capture_init()` | codec I²C init (failure latched into `s_last_error`), route mic→ADC, set gain, **hook `I2S_DMA_RX_Callback` first** (vendor IRQ does no NULL check), then configure I²S2 master clocks + I²S2_EXT slave RX, arm DMA double-buffer (gated until start) |
| `audio_capture_start()` | reset ring write head + total counter + chunk toggle, call `I2Sxext_Recorde_Start()` (opens DMA gate) |
| `audio_capture_stop()` | call `I2Sxext_Recorde_Stop()`, return clamped sample count (`min(total, RING_SAMPLES)`) |
| `audio_capture_get_last_error()` | returns `AUDIO_CAPTURE_ERR_CODEC` if `wm8978_Init()` failed during init, else `AUDIO_CAPTURE_OK` |
| `audio_capture_dma_callback()` | ISR-context: drain a 256-sample DMA chunk into a 16k-sample circular ring buffer |
| `audio_capture_get_last_second()` | snapshot the most recent 16000 samples (oldest-first); atomic w.r.t. head + total counters via single-read latch |

### Memory footprint

| Region | Size | Where |
|---|---|---|
| `s_dma_buf[2][256]` | 1 KB | BSS — DMA double-buffer (matches SDD §4) |
| `s_ring[16000]` | 32 KB | BSS — exactly 1 second @ 16 kHz int16 |
| State (head, total, chunk) | 12 B | BSS |
| **Total** | **~33 KB** | within SDD §4 audio module budget |

If 33 KB is too much for the system RAM map, options:
- Drop ring to 0.5 s (16 KB) and require user to start recording
  shortly before the keyword (fits the PTT model better anyway).
- Move ring to CCM (Core-Coupled Memory, 64 KB on PM32F407) — CCM is
  not DMA-accessible, but `s_dma_buf` is in regular SRAM and we copy
  into the ring on the M4 itself, so CCM is fine for the ring.

### Vendor IRQ hook subtlety

`I2Sxext_RX_DMA_STREAM_IRQFUN` (vendor) calls `I2S_DMA_RX_Callback()`
which is a `void (*)(void)` — **does not** receive the buffer pointer.
We track which DMA buffer was filled via a software toggle in
`s_next_chunk`. This works because:

1. The first TC fires after buf0 is full — we toggle, dispatch buf0.
2. The second TC fires after buf1 is full — we toggle, dispatch buf1.
3. Cycle repeats. As long as the toggle starts at 0 and never gets out
   of sync with the DMA's M0AR/M1AR alternation (which it can't —
   they're both tied to the TC interrupt 1:1), we're fine.

If we ever see the IRQ fire less or more than once per chunk (FIFO
stalls, error interrupts), the toggle will desync. The vendor BSP
masks DMA error / FIFO interrupts so this is not a real risk.

## What's NOT done in this layer

- **PTT (push-to-talk) gating**: the SW1 / PA0 button GPIO + ISR is in
  `src/controller/logic/ptalk.{c,h}` (already imported by Phase 4).
  `app/main.c` will tie SW1-press to `audio_capture_start()` and
  SW1-release to `audio_capture_stop() -> get_last_second() -> kws_engine`.
- **VAD energy gate**: handled in `logic/energy_accum.c` (Phase 4) +
  the C MFCC's CMVN already absorbs DC offset.
- **Sample format conversion**: `get_last_second()` outputs `int16_t`.
  The MFCC port (`wip/mfcc_c_port/mfcc.c`) takes `float` in `[-1, +1]`.
  `kws_engine.c` should do the int16 → float scaling
  (`f = (float)s / 32768.0f`) just before calling `mfcc_compute`.

## Integration plan (post-Phase-8)

1. `mkdir -p src/controller/bsp/`
2. `cp wip/bsp_wm8978_port/audio_capture.{h,c} src/controller/bsp/`
3. Apply the Makefile delta in this doc to whichever Makefile becomes
   the firmware top-level (currently `src/controller/hello/Makefile`
   builds only `hello`; M2 will need a parallel `src/controller/Makefile`
   or a recursive build).
4. Add a M2 acceptance test (per SDD §11.2):
   - Boot, init audio + I²S, start capture
   - After ~1 s, stop, dump ring via UART hexdump
   - Listen / inspect — should see your voice clearly, no clipping
5. Optional but recommended: add a loopback variant that ALSO routes
   `s_ring` → I²S TX → speaker (vendor BSP supports it via
   `I2Sx_TX_DMA_Init`). That's the literal "麥克風收音 loop-back 到喇叭"
   in the milestone description.

## Known gaps / future work

- **No clock-tree config here.** `bsp_clock.c` (PLLI2S 16 kHz path)
  must be set up before `audio_capture_init()`. Vendor sample's
  `system_pm32f4xx.c` configures PLL but not PLLI2S — we'll need to
  add `RCC_PLLI2SConfig` + `RCC_PLLI2SCmd(ENABLE)` in our own
  `bsp_clock.c`. SDD §3.1 has the target frequencies.
- **No I²S MCLK frequency check.** If MCLK isn't at the expected ratio
  (256·fs = 4.096 MHz for 16 kHz), the codec sync will fail silently.
  Add an oscilloscope probe on PC6 during M2 bring-up.
- **No mic-gain auto-calibration.** Hardcoded `wm8978_SetMicGain(35)`.
  If the EVB mic ends up at very different gain from the training-data
  mic, this becomes the distribution-shift knob to tune.
