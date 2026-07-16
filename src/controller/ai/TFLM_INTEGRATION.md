# tflm_wrapper — TensorFlow Lite Micro façade for VoiceMotion KWS

C-callable thin layer over TFLM. Sits between MFCC features (float32
[40][49]) and the existing `confidence.h` decision contract (raw int8[6]).

## Files

| File | What |
|---|---|
| `tflm_wrapper.h` | C-callable API + arena size knob + status enum |
| `tflm_wrapper.cc` | C++ implementation. Exposes `extern "C"` for plain-C callers |
| `README.md` | This file — integration plan + diagnostics |

## API

```c
#include "tflm_wrapper.h"

tflm_status_t r = tflm_init();
if (r != TFLM_OK) { /* bail */ }

float features[40][49];          /* from mfcc_compute() */
int8_t raw_softmax[6];

r = tflm_invoke(features, raw_softmax);
if (r != TFLM_OK) { /* bail */ }

/* Hand off to logic layer — already imported by Phase 4 */
kws_decision_t d = confidence_from_int8_softmax(raw_softmax);
if (d.accepted) { /* fire d.label */ }
```

## Memory footprint

| Region | Size | Notes |
|---|---|---|
| `s_tensor_arena` | **50 KB BSS** | Tunable via `TFLM_TENSOR_ARENA_SIZE`. Arena holds activations + intermediate tensors. After first inference, `tflm_used_arena_bytes()` reports actual usage — tune down to (used + ~4 KB headroom). |
| Interpreter / resolver storage | ~1 KB BSS | Placement-new'd into static buffers; avoids the heap |
| Cached state | ~24 B BSS | Tensor pointers + scale/zp |
| Model (Flash) | ~21–43 KB | `model_kws_tflite[]` const array, see [model size discrepancy](#model-size-discrepancy) below |
| TFLM runtime (Flash) | ~25–40 KB | `tensorflow/lite/micro/*.cc` files |
| Op kernels (Flash) | ~30–50 KB | One `.cc` per AddBuiltin call. Currently 9 ops registered. |
| **Total Flash** | ~80–130 KB | Easily fits in 1 MB |
| **Total SRAM** | ~51 KB | ~25% of 192 KB; leaves room for audio_capture (33 KB) + stack + TFLM scratch |

## Model size: keep `model.tflite` and `model_kws.c` in sync

`src/ml/models/model_kws.c` is auto-generated from
`src/ml/models/model.tflite` by `python -m voicemotion_kws.export`.
Running `quantize` then forgetting `export` leaves the C array stale —
the firmware would link a different model than the one Python tested.

Verify three-way consistency at any time:

```bash
python -c "
import re, os
text = open('src/ml/models/model_kws.c').read()
declared  = int(re.search(r'len = (\d+)u', text).group(1))
hex_count = len(re.findall(r'0x[0-9a-fA-F]{2}', text))
file_size = os.path.getsize('src/ml/models/model.tflite')
print(file_size, declared, hex_count, file_size == declared == hex_count)
"
```

All three numbers should match (currently 20824 bytes). If not, re-run:

```bash
cd src/ml
python -m voicemotion_kws.export
```

This bug actually shipped in an earlier version of this branch (model
was 20824 bytes but the C array's declared length was 44344u, ~2× too
big — it pointed at an older training snapshot still embedded in the
generated file). Caught during code review; resolved by re-running
`export`. If any future model edit goes through `train` + `quantize`
without `export`, the same drift will reappear.

## Op resolver — current registrations

The `MicroMutableOpResolver<11>` registers a defensive superset of
ops a typical DS-CNN uses:

| Op | Why it's likely needed |
|---|---|
| `Conv2D` | First DS-CNN block — full convolution over MFCC time × freq |
| `DepthwiseConv2D` | DS-CNN's distinguishing primitive — separable conv blocks |
| `FullyConnected` | Final classifier head |
| `Softmax` | Output activation |
| `Reshape` | Between conv blocks and FC head |
| `AveragePool2D` | Global pooling before FC, canonical for DS-CNN |
| `MaxPool2D` | Defensive — some converters/training scripts use max-pool |
| `Quantize` / `Dequantize` | TFLite int8 graph-boundary ops |
| `Relu` | DS-CNN activation (one of these two is used) |
| `Relu6` | DS-CNN activation alternative — registered defensively |

Trim once bring-up is stable: dump the actual op list, drop unused
AddXxx() calls, lower `kNumOps` to match. Each dropped op saves ~2 KB
flash via `--gc-sections`.

If `tflm_init()` fails with TFLM_ERR_VERSION-ish output mentioning
"Could not find op 'X'", dump the model's op list:

```bash
python -c "
import tensorflow as tf
m = tf.lite.Interpreter(model_path='src/ml/models/model.tflite')
m.allocate_tensors()
for op in m._get_ops_details():
    print(op['op_name'])
"
```

Then add the missing one to the `s_resolver->AddXxx()` calls and bump
`kNumOps` to match.

## Build integration (post-Phase-8)

### 1. Vendor TFLM source

```bash
git clone --depth 1 https://github.com/tensorflow/tflite-micro \
          third_party/tflite-micro
```

The relevant subset for the firmware Makefile:

```make
TFLM := third_party/tflite-micro
TFLM_C_SOURCES := \
    $(TFLM)/tensorflow/lite/micro/micro_interpreter.cc \
    $(TFLM)/tensorflow/lite/micro/micro_allocator.cc \
    $(TFLM)/tensorflow/lite/micro/micro_log.cc \
    $(TFLM)/tensorflow/lite/micro/micro_resource_variable.cc \
    $(TFLM)/tensorflow/lite/micro/micro_context.cc \
    $(TFLM)/tensorflow/lite/micro/system_setup.cc \
    $(TFLM)/tensorflow/lite/micro/recording_micro_allocator.cc \
    $(TFLM)/tensorflow/lite/micro/memory_helpers.cc \
    $(TFLM)/tensorflow/lite/micro/flatbuffer_utils.cc \
    $(TFLM)/tensorflow/lite/micro/debug_log.cc \
    $(TFLM)/tensorflow/lite/c/common.cc \
    $(TFLM)/tensorflow/lite/core/api/error_reporter.cc \
    $(TFLM)/tensorflow/lite/core/api/flatbuffer_conversions.cc \
    $(TFLM)/tensorflow/lite/core/api/op_resolver.cc \
    $(TFLM)/tensorflow/lite/core/api/tensor_utils.cc \
    $(TFLM)/tensorflow/lite/kernels/internal/quantization_util.cc \
    $(TFLM)/tensorflow/lite/kernels/kernel_util.cc \
    \
    $(TFLM)/tensorflow/lite/micro/kernels/conv.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/conv_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/depthwise_conv.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/depthwise_conv_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/fully_connected.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/fully_connected_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/softmax.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/softmax_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/reshape.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/pooling.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/pooling_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/quantize.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/quantize_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/dequantize.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/dequantize_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/activations.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/activations_common.cc \
    $(TFLM)/tensorflow/lite/micro/kernels/kernel_util.cc

C_INCLUDES += \
    -I$(TFLM) \
    -I$(TFLM)/third_party/flatbuffers/include \
    -I$(TFLM)/third_party/gemmlowp \
    -I$(TFLM)/third_party/ruy

# TFLM is C++17. The hello-world Makefile only does C — add:
CXX := arm-none-eabi-g++
CXXFLAGS := $(CFLAGS) -std=gnu++17 -fno-exceptions -fno-rtti \
            -fno-threadsafe-statics -fno-use-cxa-atexit
```

Pin to a specific tflite-micro commit. The exact file list above is
what worked for tflite-micro at commit `~mid-2025`; later upstream
refactors may rename or split these.

### 2. Wire model_kws.c into the link

```make
C_SOURCES += src/ml/models/model_kws.c
```

(Or copy it into the firmware tree under `src/controller/ai/model/` if
you prefer one source path; the wrapper finds the symbols by extern
declaration either way.)

### 3. Drop in the wrapper

```bash
mkdir -p src/controller/kws
cp wip/tflm_wrapper/{tflm_wrapper.h,tflm_wrapper.cc} src/controller/kws/
```

```make
C_SOURCES   += src/controller/kws/tflm_wrapper.cc   # ← built by g++
C_INCLUDES  += -Isrc/controller/kws
```

(Strictly the `.cc` should go in a `CXX_SOURCES` list with `g++`, not
`gcc`. The Phase 3 `hello/Makefile` is C-only — when M3 lands, the
top-level firmware Makefile must split sources by extension.)

## Validation plan

Two layers, both essential:

### Host validation: feature → softmax round-trip on PC

Phase 6 goldens give us `(40, 49)` MFCC tensors for known signals. We
already verified `mfcc.c`'s output matches them (see
`wip/mfcc_c_port/numpy_mirror_test.py`). Now we want to verify
**`tflm_invoke()` produces the same softmax** as the Python reference.

Plan:
1. Cross-compile `tflm_wrapper.cc` on host (Linux/WSL is easier than
   Windows for TFLM's build system).
2. Write a small driver that loads a golden `.npy` MFCC, runs
   `tflm_invoke()`, prints the int8 softmax.
3. Compare against `tf.lite.Interpreter` output on the same MFCC.
4. They should match within ±1 LSB (rounding differences in lrintf vs
   numpy.round on tied values).

### On-target validation: end-to-end at boot

Once M2 + M3 are linked into firmware:
1. Hardcode `synthesize('sine_1000hz_1s')` audio into firmware
   (16000 float32 samples is 64 KB Flash — keep as `const`).
2. At boot: `mfcc_compute -> tflm_invoke -> dump softmax over UART`.
3. Compare to the Python value (well-known: nearly all probability
   on `silence` since 1 kHz pure tone isn't a keyword).

## Known limitations / future work

- **No multi-instance support.** Singleton state in anonymous namespace.
  If you ever want two models loaded simultaneously, refactor to
  pass-by-handle. Not needed for the contest.
- **No exception safety.** TFLM is built with `-fno-exceptions`; we
  return error codes instead. Don't add `try/catch` here — they bloat
  flash and break the C-callable contract.
- **No async / interrupt-context safety.** `tflm_invoke()` is meant to
  be called from main-thread context only. The KWS engine runs after a
  PTT release event, never from an ISR.
- **Op resolver list is best-guess.** Without seeing the exact ops in
  the .tflite (the Python script in §"Op resolver" above is the
  authoritative way), we may have over- or under-registered. Bring the
  size of `kNumOps` down to actual count after first successful run to
  shave ~2 KB flash per dropped op.
