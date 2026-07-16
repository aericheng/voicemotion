"""Algorithm-level validation of `src/controller/ai/mfcc.c`.

Compiling `mfcc.c` for the host is a yak shave (it calls
`arm_rfft_fast_f32` from CMSIS-DSP, which has no x86 build configured
in this repo). Instead this test rebuilds the entire MFCC pipeline in
pure numpy, mirroring `mfcc.c` step-for-step. No librosa, no
scipy.fft.dct — every operation here maps 1:1 to a line in `mfcc.c`.
If this Python mirror matches the goldens in
tests/python/fixtures/goldens/, then the C algorithm is correct
(modulo float32 vs float64 rounding, which we expect ~1e-3 of).

If a test fails, the diff localises the bug:
  - Pre-emphasis differs?     Check mfcc.c step 1.
  - Power spectrum differs?   Check FFT packing or window.
  - log_mel differs?          Check mel filterbank weights or boundaries.
  - DCT differs?              Check ortho-norm constants.
  - CMVN differs?             Check mean/std formulae.

What this does NOT verify (covered separately):
  - CMSIS-DSP `arm_rfft_fast_f32` packed-output unpack — only verified
    on-target.
  - M4F float32 vs Python float64 deviation — expected ≤ ~1e-4 absolute,
    will surface in the on-target Phase 8 smoke test.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

# conftest.py adds src/ml/ and scripts/ to sys.path.
from voicemotion_kws.config import (
    HOP_LEN,
    MEL_F_MAX,
    MEL_F_MIN,
    N_FFT,
    N_FRAMES,
    N_MELS,
    N_MFCC,
    N_SAMPLES,
    PRE_EMPHASIS,
    SAMPLE_RATE,
)
from mfcc_golden.generate import SIGNALS, synthesize


# ─── Step-for-step mirror of src/controller/ai/mfcc.c ────────────────────


def _hz_to_mel_htk(hz):
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz_htk(mel):
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _init_hamming_window() -> np.ndarray:
    """mfcc.c::init_hamming_window() — periodic, denominator N (NOT N-1).

    Matches librosa.stft's `scipy.signal.get_window('hamming', N,
    fftbins=True)`. Using N-1 (numpy.hamming) instead diverges spectral
    leakage on tonal signals by ~8 in FFT magnitude.
    """
    n = np.arange(400, dtype=np.float64)  # FRAME_LEN = 400
    return 0.54 - 0.46 * np.cos(2.0 * np.pi * n / 400)


def _init_mel_filterbank() -> np.ndarray:
    """mfcc.c::init_mel_filterbank() — HTK scale, peak weight = 1.0.

    Returns dense (N_MELS, N_BINS) matrix for clarity. mfcc.c stores
    sparsely; the dense version here matches numerically.
    """
    n_bins = N_FFT // 2 + 1
    boundaries_mel = np.linspace(
        _hz_to_mel_htk(MEL_F_MIN),
        _hz_to_mel_htk(MEL_F_MAX),
        N_MELS + 2,
    )
    boundaries_hz = _mel_to_hz_htk(boundaries_mel)
    bin_freqs = np.arange(n_bins) * (SAMPLE_RATE / N_FFT)

    fb = np.zeros((N_MELS, n_bins), dtype=np.float64)
    for m in range(N_MELS):
        f_low, f_center, f_high = boundaries_hz[m : m + 3]
        for k in range(n_bins):
            f = bin_freqs[k]
            if f <= f_low or f >= f_high:
                w = 0.0
            elif f <= f_center:
                w = (f - f_low) / (f_center - f_low)
            else:
                w = (f_high - f) / (f_high - f_center)
            fb[m, k] = max(0.0, w)
    return fb


def _init_dct_table() -> np.ndarray:
    """mfcc.c::init_dct_table() — DCT-II ortho-norm.

    table[k][m] = c[k] * cos(π k (2m+1) / (2N))
    c[0] = sqrt(1/N), c[k>0] = sqrt(2/N).
    """
    table = np.zeros((N_MFCC, N_MELS), dtype=np.float64)
    c0 = np.sqrt(1.0 / N_MELS)
    ck = np.sqrt(2.0 / N_MELS)
    for k in range(N_MFCC):
        scale = c0 if k == 0 else ck
        for m in range(N_MELS):
            angle = np.pi * k * (2 * m + 1) / (2 * N_MELS)
            table[k, m] = scale * np.cos(angle)
    return table


def _mfcc_compute_mirror(audio: np.ndarray) -> np.ndarray:
    """Pure-numpy translation of mfcc.c::mfcc_compute().

    Precision: intermediates in float64 (matches librosa internals);
    output cast to float32 (matches goldens). Drift between this mirror
    and the goldens (currently max ~0.0015) indicates a structural bug
    in the C port. Float32-level rounding drift between the C port and
    Python is verified separately on-target.
    """
    audio = np.asarray(audio, dtype=np.float64)
    assert audio.shape == (N_SAMPLES,), f"audio shape {audio.shape}"

    hamming = _init_hamming_window()
    mel_fb = _init_mel_filterbank()
    dct_tbl = _init_dct_table()
    log_floor = 1e-6

    mfcc = np.zeros((N_MFCC, N_FRAMES), dtype=np.float64)

    # librosa.stft pads the win_length=400 window to N_FFT=512 by centring,
    # then multiplies an N_FFT-sample audio frame with the centred window.
    # Effective audio coverage per frame is
    #   [offset+win_pad : offset+win_pad+FRAME_LEN).
    win_pad = (N_FFT - 400) // 2  # = 56

    for f in range(N_FRAMES):
        offset = f * HOP_LEN

        # Step 1+2: read N_FFT audio samples with on-the-fly pre-emphasis,
        # then apply the centre-padded window.
        padded = np.zeros(N_FFT, dtype=np.float64)
        for kk in range(400):  # FRAME_LEN
            audio_idx = offset + win_pad + kk
            if audio_idx == 0:
                x = audio[0]
            elif audio_idx < N_SAMPLES:
                x = audio[audio_idx] - PRE_EMPHASIS * audio[audio_idx - 1]
            else:
                x = 0.0
            padded[win_pad + kk] = x * hamming[kk]

        # Step 3a: real FFT.
        spectrum = np.fft.rfft(padded)
        # Step 3b: power spectrum |X|^2.
        power = (spectrum.real ** 2) + (spectrum.imag ** 2)
        # Step 4: mel filterbank.
        mel_e = mel_fb @ power
        # Step 5: log with floor.
        log_mel = np.log(np.maximum(mel_e, log_floor))
        # Step 6: DCT-II ortho-norm.
        mfcc[:, f] = dct_tbl @ log_mel

    # Step 7: per-utterance CMVN (per-coefficient row mean/std).
    mean = mfcc.mean(axis=1, keepdims=True)
    std = mfcc.std(axis=1, keepdims=True) + 1e-8
    mfcc = (mfcc - mean) / std

    return mfcc.astype(np.float32)


# ─── Tests ──────────────────────────────────────────────────────────────


GOLDENS_DIR = Path(__file__).resolve().parents[2] / "tests" / "python" / "fixtures" / "goldens"


@pytest.mark.parametrize(
    "name,spec",
    SIGNALS,
    ids=[name for name, _ in SIGNALS],
)
def test_mfcc_c_mirror_matches_golden(name: str, spec: dict) -> None:
    """The numpy mirror of mfcc.c must reproduce each golden within
    tolerance. A failure here means mfcc.c's algorithm has drifted
    from the Python reference — fix mfcc.c, do NOT regenerate the
    goldens (they pin the model's training-time feature distribution).
    """
    golden_path = GOLDENS_DIR / f"{name}.npy"
    assert golden_path.exists(), (
        f"{golden_path} missing — run the mfcc_golden generator first: "
        f"`python -m mfcc_golden.generate --out-dir tests/python/fixtures/goldens`"
    )
    golden = np.load(golden_path)
    mine = _mfcc_compute_mirror(synthesize(spec))

    assert mine.shape == golden.shape, (
        f"shape drift for {name}: mirror {mine.shape}, golden {golden.shape}"
    )

    # Silence is uninformative — CMVN of an all-zero log-mel produces 0/0
    # which we floor to a stable value, but tiny noise can flip signs.
    # Use a looser tolerance for it.
    if name.startswith("silence"):
        atol = 1e-2
    else:
        atol = 5e-3

    diff = np.abs(mine - golden)
    max_abs = float(diff.max())
    assert max_abs < atol, (
        f"{name}: numpy mirror diverges from golden by {max_abs:.6f} "
        f"(tolerance {atol}). The C port's algorithm has drifted from "
        f"the Python reference — investigate which step changed before "
        f"changing the tolerance."
    )
