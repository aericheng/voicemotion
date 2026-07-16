# External dependencies — `vendor/` clones

Three big upstream codebases sit under `vendor/` and are **gitignored**.
Fresh clones of this repo need to re-fetch them; this file documents
what / why / which version, so re-fetching is reproducible.

| Dependency | Path | Repo | Pinned at | Used by |
|---|---|---|---|---|
| **PM32F407 vendor pack** | `vendor/PM32F407_pack/` | (Panjit/Metawells private) | extracted from `強茂.7z` (memory/reference_vendor_7z.md) | M0 hello, M2 audio_demo, M3 |
| **TensorFlow Lite Micro** | `vendor/tflite-micro/` | https://github.com/tensorflow/tflite-micro | `main` @ `9f5ac257ee7f6a07f1f3c28aa1c86411c05f11e3` (2026-05) | M3 (kws_demo) |
| **ARM CMSIS-DSP** | `vendor/CMSIS-DSP/` | https://github.com/ARM-software/CMSIS-DSP | tag `v1.17.0` | M3 (mfcc.c — `arm_rfft_fast_f32`) |
| **Google FlatBuffers** | `vendor/flatbuffers/` | https://github.com/google/flatbuffers | tag `v25.9.23` (must match TFLM's schema_generated.h baked version) | M3 (TFLM transitive header dependency) |
| **Google gemmlowp** | `vendor/gemmlowp/` | https://github.com/google/gemmlowp | head (header-only, version not pinned) | M3 (TFLM int8 quantize ops) |
| **Google ruy** | `vendor/ruy/` | https://github.com/google/ruy | head (header-only for TFLM use) | M3 (TFLM reference kernels' `ruy/profiler/instrumentation.h` stub) |

## Why each

### TFLite Micro

- M3 needs the int8-quantised DS-CNN to run on the PM32F407.
- TFLM does not tag releases on a regular cadence — `main` is the
  recommended branch per upstream's docs. We pin a specific commit hash
  for reproducibility.
- Apache 2.0 licensed.
- ~150 MB shallow clone.

### ARM CMSIS-DSP

- `wip/mfcc_c_port/mfcc.c` calls `arm_rfft_fast_f32` for the 512-point
  real FFT inside the MFCC pipeline. Vendor PM32F407 pack ships the
  `arm_math.h` umbrella header (252 KB) but **NOT** the `Source/`
  subtree with the actual `.c` implementations. We bring those in
  separately from ARM official.
- Apache 2.0 licensed.
- `v1.17.0` is the latest stable tag as of 2026-05.
- ~100 MB shallow clone.

### FlatBuffers + gemmlowp + ruy — TFLM transitive deps

TFLM's source tree references `flatbuffers/flatbuffers.h`, a few
gemmlowp headers, and `ruy/profiler/instrumentation.h` but **does not
vendor any of them** — Bazel-based builds fetch via `@flatbuffers` /
`@gemmlowp` / `@ruy` external repos. For our non-Bazel firmware build
we clone them directly.

`tensorflow/lite/schema/schema_generated.h` contains a
`static_assert(FLATBUFFERS_VERSION_*)` that pins flatbuffers to a
specific tag. As of the pinned TFLM commit (`9f5ac257...`), that's
`v25.9.23` — newer flatbuffers releases break the assert. If the TFLM
commit is bumped, re-pin flatbuffers to whatever version that commit's
`schema_generated.h` expects.

gemmlowp + ruy are header-only for TFLM's reference-kernel use; head is
fine. ruy's `profiler/instrumentation.h` provides no-op profiling stubs
that get compiled away — so we don't need ruy's full implementation.

### CMSIS-NN — deliberately deferred

NOT cloned. Rationale (YAGNI):

- TFLM ships a reference (pure-C) implementation of every kernel. Without
  CMSIS-NN, inference works — just slower (3–5× on Cortex-M4F for typical
  CNN ops).
- KWS v0.2 inference doesn't need to be fast in absolute terms — once-per-
  second invocation budget is ~1000 ms; even a slow reference inference
  should land in 100–300 ms range, well inside.
- If Phase 5 measures inference > 300 ms and that becomes a UX problem,
  add CMSIS-NN at that point. Until then it's complexity we don't need.

## Re-fetch (fresh clone)

From the repo root, after extracting `強茂.7z` per memory/reference_vendor_7z.md:

```bash
# TFLM — pin to the same commit by hash (NOT just `main`, which moves)
git clone https://github.com/tensorflow/tflite-micro.git vendor/tflite-micro
cd vendor/tflite-micro
git checkout 9f5ac257ee7f6a07f1f3c28aa1c86411c05f11e3
cd ../..

# CMSIS-DSP — pin to tag (stable, won't move)
git clone --depth 1 --branch v1.17.0 \
    https://github.com/ARM-software/CMSIS-DSP.git vendor/CMSIS-DSP
```

A shallow clone (`--depth 1`) is fine for both — we only consume their
trees, don't contribute upstream patches from this checkout.

## Disk-space budget (measured, not estimated)

| | After fresh clone | After build (worst case) |
|---|---|---|
| `vendor/PM32F407_pack/` | 166 MB | 166 MB (already present) |
| `vendor/tflite-micro/` | **43 MB** (shallow, depth=1) | + a few MB of `.o` |
| `vendor/CMSIS-DSP/` | **254 MB** (shallow, depth=1; CMSIS-DSP carries pre-generated test fixtures) | + a few MB of `.o` |
| `vendor/flatbuffers/` | **28 MB** (full clone, then `git checkout v25.9.23`) | unchanged |
| `vendor/gemmlowp/` | **6.7 MB** (shallow, depth=1) | unchanged (header-only) |
| `vendor/ruy/` | **2.5 MB** (shallow, depth=1) | unchanged (header-only for TFLM use) |
| **Total** | **~500 MB** | ~500 MB |

All under `vendor/` so the `.gitignore` rule `vendor/` covers everything.
A `git status` in a fresh clone after the three vendor extractions/clones
should show nothing modified.

## Licence summary

All three deps are Apache 2.0 (TFLM, CMSIS-DSP) or proprietary-but-
distributable for end users (Metawells PM32F407 pack — comes with the
official IDE bundle and is intended for users of the silicon). No
copyleft. No clearance needed for the contest demo.

If we ever ship the firmware as open-source, the build artefact will
embed Apache 2.0 code, so the firmware repo's effective licence becomes
"Apache 2.0 + whatever Panjit's pack licence says" — typically requires
attributing both in a `THIRD_PARTY_LICENSES` file. Not blocking for
2026-05 contest demo; pick up before any public release.

## What's NOT vendored / cloned

- arm-none-eabi-gcc — installed via `winget install
  Arm.GnuArmEmbeddedToolchain`. Not under `vendor/`.
- pyOCD, J-Link Commander — host-side flash tooling, not a build dep.
- Python (numpy, librosa, pytest) — host-side dev tooling, installed
  globally via `pip`.
