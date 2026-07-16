"""Data augmentation for KWS training.

Augmentations (SDD §9.1):
  1. Background noise mixing  — SNR in [NOISE_SNR_MIN_DB, NOISE_SNR_MAX_DB]
  2. Time shift               — circular roll up to ±TIME_SHIFT_MAX_SAMPLES
  3. Volume jitter            — random gain in [VOLUME_GAIN_MIN_DB, VOLUME_GAIN_MAX_DB]

Each augmentation is applied independently according to its own probability.
"""
from __future__ import annotations

import numpy as np

from .config import (
    N_SAMPLES,
    NOISE_SNR_MIN_DB, NOISE_SNR_MAX_DB,
    TIME_SHIFT_MAX_SAMPLES,
    VOLUME_GAIN_MIN_DB, VOLUME_GAIN_MAX_DB,
    AUG_NOISE_PROB, AUG_SHIFT_PROB, AUG_VOLUME_PROB,
)


class Augmentor:
    """Stateful augmentor.  Use a fixed-seed numpy RNG for reproducibility."""

    def __init__(
        self,
        noise_clips: list[np.ndarray] | None = None,
        rng: np.random.Generator | None = None,
    ):
        """
        Args:
            noise_clips: list of float32 mono arrays (any length ≥ N_SAMPLES).
                         Pass None or [] to skip noise augmentation.
            rng:         numpy Generator for reproducible augmentation.
                         Pass np.random.default_rng(AUG_SEED) for deterministic cache.
        """
        self.noise_clips = noise_clips or []
        self.rng = rng if rng is not None else np.random.default_rng()

    def __call__(self, y: np.ndarray) -> np.ndarray:
        """Apply random augmentation in-place and return clipped result."""
        y = y.copy()

        if self.rng.random() < AUG_SHIFT_PROB:
            y = self._time_shift(y)

        if self.rng.random() < AUG_VOLUME_PROB:
            y = self._volume_jitter(y)

        if self.noise_clips and self.rng.random() < AUG_NOISE_PROB:
            y = self._add_noise(y)

        return np.clip(y, -1.0, 1.0)

    # ─── individual augmentations ─────────────────────────────────────────

    def _time_shift(self, y: np.ndarray) -> np.ndarray:
        shift = int(self.rng.integers(
            -TIME_SHIFT_MAX_SAMPLES, TIME_SHIFT_MAX_SAMPLES + 1
        ))
        return np.roll(y, shift)

    def _volume_jitter(self, y: np.ndarray) -> np.ndarray:
        gain_db = float(self.rng.uniform(VOLUME_GAIN_MIN_DB, VOLUME_GAIN_MAX_DB))
        return y * (10.0 ** (gain_db / 20.0))

    def _add_noise(self, y: np.ndarray) -> np.ndarray:
        idx = int(self.rng.integers(len(self.noise_clips)))
        noise = _random_crop(self.noise_clips[idx], N_SAMPLES, self.rng)
        snr_db = float(self.rng.uniform(NOISE_SNR_MIN_DB, NOISE_SNR_MAX_DB))
        return _mix_at_snr(y, noise, snr_db)


# ─── helpers ──────────────────────────────────────────────────────────────────

def _random_crop(
    clip: np.ndarray, length: int, rng: np.random.Generator
) -> np.ndarray:
    if len(clip) <= length:
        repeat = int(np.ceil(length / len(clip)))
        return np.tile(clip, repeat)[:length]
    start = int(rng.integers(len(clip) - length))
    return clip[start : start + length]


def _mix_at_snr(
    signal: np.ndarray, noise: np.ndarray, snr_db: float
) -> np.ndarray:
    sig_power   = float(np.mean(signal ** 2)) + 1e-10
    noise_power = float(np.mean(noise  ** 2)) + 1e-10
    target_noise_power = sig_power / (10.0 ** (snr_db / 10.0))
    scale = float(np.sqrt(target_noise_power / noise_power))
    return signal + scale * noise
