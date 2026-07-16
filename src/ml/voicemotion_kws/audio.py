"""WAV loading + normalization utilities."""
from __future__ import annotations

import numpy as np
import soundfile as sf
import librosa

from .config import SAMPLE_RATE, N_SAMPLES


def load_wav(path: str) -> np.ndarray:
    """Load any audio file → float32 mono array of exactly N_SAMPLES samples.

    Returns array in [-1.0, 1.0]. Resamples if needed. Pads with zeros or
    crops to the highest-energy 1-second slice (see _fix_length below).
    """
    y, sr = sf.read(path, dtype="float32", always_2d=False)

    if y.ndim > 1:
        y = y.mean(axis=1)  # downmix to mono

    if sr != SAMPLE_RATE:
        y = librosa.resample(y, orig_sr=sr, target_sr=SAMPLE_RATE)

    return _fix_length(y, N_SAMPLES)


def _fix_length(y: np.ndarray, length: int) -> np.ndarray:
    """Pad with zeros, or crop to the highest-energy `length`-sample window.

    Uses the loudest 1-second slice (sliding RMS) rather than a naive centre
    crop, so a 2-second recording where the keyword sits near the start or
    end isn't silently chopped off. Mirrors the same logic in
    scripts/ingest_m4a.py so PC-side inference matches the training crop.
    """
    n = len(y)
    if n == length:
        return y
    if n < length:
        return np.pad(y, (0, length - n), mode="constant")
    sq = y.astype(np.float32) ** 2
    csum = np.concatenate(([0.0], np.cumsum(sq)))
    energy = csum[length:] - csum[:-length]
    start = int(np.argmax(energy))
    return y[start : start + length]


def pcm16_to_float(pcm: np.ndarray) -> np.ndarray:
    """Convert int16 PCM array to float32 [-1, 1]."""
    return pcm.astype(np.float32) / 32768.0


def float_to_pcm16(y: np.ndarray) -> np.ndarray:
    """Convert float32 [-1, 1] to int16 PCM."""
    return np.clip(y * 32768.0, -32768, 32767).astype(np.int16)
