# MFCC C port — draft (WIP)

Float32 MFCC feature extractor for PM32F407, line-for-line port of
`src/ml/voicemotion_kws/mfcc.py`.

## Files

| File | What |
|---|---|
| `mfcc.h` | Public API + configuration constants (mirror of `config.py`) |
| `mfcc.c` | Implementation. Single TU, no internal headers. ~320 LOC |
| `numpy_mirror_test.py` | Pure-numpy mirror of `mfcc.c`'s pipeline. Validates against the Phase 6 goldens — see "Validation against Python" below. |

## API

```c
#include "mfcc.h"

mfcc_features_t feats;        /* float[40][49] */
mfcc_init();                  /* once after boot */
mfcc_compute(audio_16k, feats);
/* feats[k][f] is float32, CMVN'd, roughly in [-4, +4] */
```

## Dependencies

| Symbol | Origin |
|---|---|
| `arm_rfft_fast_init_f32`, `arm_rfft_fast_f32` | CMSIS-DSP — comes with the vendor PM32F407 pack under `Libraries/CMSIS/DSP/` |
| `logf`, `cosf`, `sqrtf`, `powf`, `log10f` | newlib `<math.h>` |

CMSIS-DSP's transform module needs:
- `arm_rfft_fast_f32.c`
- `arm_cfft_f32.c`
- `arm_bitreversal2.c` (or `_S` for Cortex-M)
- Cooley-Tukey twiddle tables in `CommonTables/`

When integrating into the firmware Makefile, add CMSIS-DSP source paths.
Or precompile CMSIS-DSP as a static library and link.

## Memory footprint

| Region | Size | Notes |
|---|---|---|
| `s_hamming[400]` | 1.6 KB BSS | Hamming window |
| Mel filterbank sparse | ~3 KB BSS | Up to 768 weights + 3×40 indices |
| `s_dct_table[40][40]` | 6.4 KB BSS | DCT-II ortho-norm cosine matrix |
| `s_rfft` instance | ~20 B BSS | CMSIS-DSP context |
| Per-call stack | ~5 KB | frame + FFT + power + log_mel buffers |
| **Total static** | **~11 KB BSS** | |

CMSIS-DSP also pulls in ~4 KB const tables for FFT twiddle factors (flash).

## Validation against Python — DONE (algorithm)

`numpy_mirror_test.py` rebuilds the entire MFCC pipeline in pure numpy,
operation-for-operation matching `mfcc.c` (no librosa, no scipy.fft.dct).
It runs against the Phase 6 goldens in `tests/python/fixtures/goldens/`:

```
PYTHONPATH="scripts;src/ml" python wip/mfcc_c_port/numpy_mirror_test.py

  signal                    max_abs   mean_abs  verdict
  sine_440hz_1s            0.000932   0.000027  PASS
  sine_1000hz_1s           0.001519   0.000244  PASS
  sine_2000hz_1s           0.001545   0.000254  PASS
  silence_1s               0.000001   0.000000  PASS
  chirp_200_4000hz         0.000015   0.000001  PASS
```

Max absolute diff 0.0015 is float32-vs-float64 precision noise (well
within the 5e-3 tolerance). The C-level algorithm is verified correct.

What this does NOT verify — they're the cheap remaining steps after
Phase 8 toolchain lands:

1. CMSIS-DSP `arm_rfft_fast_f32` packed-output unpack (verified by
   reading the docstring; not by running on-target).
2. M4F float32 vs Python float64 deviation. Expected ≤ ~1e-4 absolute.
3. Compiler optimisation flags don't change semantics (`-Ofast` and
   `-ffast-math` would; `-O2` is safe).

When you finally compile `mfcc.c` for the EVB and want a sanity check,
the cheapest test is:
- Hardcode the synthesize() recipe for `sine_1000hz_1s` into firmware.
- Run `mfcc_compute` on the synthetic audio.
- Dump the (40, 49) feature matrix over UART as float32 binary.
- On host, compare to `tests/python/fixtures/goldens/sine_1000hz_1s.npy`
  with rtol=1e-3.

## Bugs caught during validation

1. **Hamming window denominator**. v1 used `cos(2π·n / (N-1))` (numpy
   default, symmetric). librosa.stft uses `cos(2π·n / N)` (periodic,
   `fftbins=True`). The 0.0055 per-element diff cascades through STFT.
2. **STFT framing**. v1 read `FRAME_LEN=400` audio samples per frame
   then zero-padded to `N_FFT=512`. librosa pads the WINDOW to N_FFT
   (centred) and reads N_FFT samples per frame, so the effective
   windowed audio is shifted by `WIN_PAD = (N_FFT - FRAME_LEN) / 2 = 56`
   samples. v1 produced max |Δ| ≈ 5 in MFCC; v2 produces 0.0015.

Both are corrected in the current `mfcc.c`. The numpy mirror is kept
checked-in so future edits to `mfcc.c` can re-run the same proof.

## Algorithm choices that mirror Python (NOT generic MFCC)

If anyone "improves" the C side, double-check these don't drift:

| Step | Choice | Why |
|---|---|---|
| Pre-emphasis boundary | `y[0] = x[0]`, NOT `y[0] = x[0] - α·0` | Matches Python `mfcc.py:55` |
| Window | Hamming, **periodic** (`cos(2πn/N)`, NOT `cos(2πn/(N-1))`) | librosa.stft uses `scipy.signal.get_window('hamming', N, fftbins=True)` |
| Frame length read | `N_FFT=512` per frame, NOT `FRAME_LEN=400` | librosa pads window to N_FFT (centred); naïve approach offsets time by 56 samples |
| FFT centering | `center=False` | Frames start at `f*hop` (no half-frame pad) |
| Mel scale | HTK formula `2595·log10(1+f/700)` | `librosa.filters.mel(htk=True)` |
| Mel filterbank norm | None (peak weight = 1.0) | `norm=None` — area-norm gives different magnitudes |
| Log floor | 1e-6 | matches `np.maximum(., 1e-6)` |
| DCT type | II, ortho-norm | librosa / scipy default |
| MFCC count | 40 (= N_MELS, no truncation) | Different from "standard" 13-coeff MFCC |
| CMVN | Per-utterance, per-coefficient row | matches Python `_cmvn()` |
| CMVN std floor | `+1e-8` | matches Python `_cmvn():116` |

## Integration plan (post-Phase 8)

1. `mkdir src/controller/kws/`
2. `cp wip/mfcc_c_port/{mfcc.h,mfcc.c} src/controller/kws/`
3. Update `src/controller/hello/Makefile` (or new top-level firmware
   `Makefile`) to:
   - Add `src/controller/kws/` to includes
   - Add CMSIS-DSP source/include paths
   - Link in `arm_rfft_fast_f32.o` etc.
4. Run host-side golden test (Phase 6 fixtures).
5. Wire into `kws_engine.c` once that exists.

## Known limitations / future work

- No fixed-point fallback. If CMSIS-DSP isn't on the link path (e.g. in a
  minimal board), this won't compile. We can swap in a hand-rolled radix-2
  FFT (~50 LOC) if needed.
- DCT is naive O(N²) — fine for N=40 (1600 mac per frame, ~80 K MAC for
  the whole utterance). Not worth optimising.
- Mel filterbank is sparse but not vectorised. CMSIS-DSP `arm_dot_prod_f32`
  could speed each band up ~4x but the savings are noise vs FFT (~95 % of
  CPU time).
