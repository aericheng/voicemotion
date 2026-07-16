"""MFCC pipeline — must match firmware CMSIS-DSP arm_mfcc_f32 exactly.

Firmware spec (SDD §9.2):
  Sample rate   16 000 Hz
  Frame length  25 ms / 400 samples
  Frame hop     20 ms / 320 samples
  Frames        49
  Mel bins      40
  FFT length    512 (zero-padded from 400)
  Window        Hamming
  Feature shape [40, 49, 1]  int8, symmetric, zero_point=0

Pipeline:
  PCM → pre-emphasis → STFT (Hamming, center=False) → power spectrum
      → mel filterbank (HTK, no normalisation) → natural log
      → DCT type-II → MFCC [40, 49]
      → CMVN (per-utterance mean/var normalisation)
      → output float32 in roughly [-4, +4]

Firmware notes:
  - CMVN MUST be implemented in mfcc.c with the same formula (subtract mean,
    divide by std per coefficient over all 49 frames).
  - Quantisation to int8 is done by TFLite: firmware reads input_scale and
    input_zero_point from the TFLite model tensor metadata, then applies:
        int8_val = clip(round(float_val / input_scale + input_zero_point), -128, 127)
  - Run `make quantize` to see the calibrated input_scale printed to stdout.
"""
from __future__ import annotations

import numpy as np
import librosa

from .config import (
    SAMPLE_RATE, FRAME_LEN, HOP_LEN, N_FFT,
    N_MELS, N_MFCC, N_FRAMES,
    MEL_F_MIN, MEL_F_MAX,
    PRE_EMPHASIS, WINDOW,
    APPLY_CMVN,
)


def compute_mfcc(y: np.ndarray) -> np.ndarray:
    """Compute MFCC features from a float32 audio array.

    Args:
        y: float32 mono audio, exactly N_SAMPLES long, range [-1.0, 1.0]

    Returns:
        float32 ndarray of shape (N_MFCC, N_FRAMES) = (40, 49)
        After CMVN, values are approximately in [-4.0, +4.0].
    """
    # 1. Pre-emphasis: x[n] = x[n] - alpha * x[n-1]
    y_emph = np.empty_like(y)
    y_emph[0] = y[0]
    y_emph[1:] = y[1:] - PRE_EMPHASIS * y[:-1]

    # 2. STFT (Hamming window, NOT center-padded — matches CMSIS-DSP frame processing)
    stft = librosa.stft(
        y_emph,
        n_fft=N_FFT,
        hop_length=HOP_LEN,
        win_length=FRAME_LEN,
        window=WINDOW,
        center=False,
    )
    power = np.abs(stft) ** 2   # (N_FFT//2+1, n_frames)

    # 3. Mel filterbank — HTK scale, no area normalisation (matches CMSIS-DSP default)
    mel_fb = librosa.filters.mel(
        sr=SAMPLE_RATE,
        n_fft=N_FFT,
        n_mels=N_MELS,
        fmin=MEL_F_MIN,
        fmax=MEL_F_MAX,
        htk=True,
        norm=None,
    )
    mel_energy = mel_fb @ power                   # (N_MELS, n_frames)

    # 4. Log (natural log, matching C logf; floor to avoid log(0))
    log_mel = np.log(np.maximum(mel_energy, 1e-6))

    # 5. DCT type-II → MFCC
    # librosa.feature.mfcc with S= skips mel+log and applies DCT directly to S.
    mfcc = librosa.feature.mfcc(S=log_mel, n_mfcc=N_MFCC)   # (N_MFCC, n_frames)

    # 6. Ensure exactly N_FRAMES columns (should always be 49 for 16000-sample input)
    mfcc = _fix_frames(mfcc, N_FRAMES)

    # 7. Per-utterance CMVN — MUST be mirrored in firmware mfcc.c
    if APPLY_CMVN:
        mfcc = _cmvn(mfcc)

    return mfcc.astype(np.float32)


# ─── helpers ──────────────────────────────────────────────────────────────────

def _fix_frames(mfcc: np.ndarray, n_frames: int) -> np.ndarray:
    """Pad (zeros) or crop (drop trailing) to exactly n_frames."""
    cur = mfcc.shape[1]
    if cur == n_frames:
        return mfcc
    if cur < n_frames:
        return np.pad(mfcc, ((0, 0), (0, n_frames - cur)), mode="constant")
    return mfcc[:, :n_frames]


def _cmvn(mfcc: np.ndarray) -> np.ndarray:
    """Cepstral Mean & Variance Normalisation (per utterance, per coefficient).

    Subtracts the temporal mean and divides by temporal std for each of the
    N_MFCC coefficient rows. Produces values roughly in [-4, +4].
    """
    mean = mfcc.mean(axis=1, keepdims=True)
    std  = mfcc.std(axis=1, keepdims=True) + 1e-8
    return (mfcc - mean) / std
