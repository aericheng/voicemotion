"""Dataset loader: data/raw/ → numpy arrays for training/eval.

Expected layout:
  data/raw/
    grasp/               *.wav
    release/             *.wav
    point/               *.wav
    stop/                *.wav
    demo/                *.wav
    silence/             *.wav
    _unknown_/           *.wav  (optional; mapped to silence class index)
    _background_noise_/  *.wav  (noise clips for augmentation)

All WAV files are auto-resampled to 16 kHz / mono / 1 second.
"""
from __future__ import annotations

import hashlib
import os
import re
import glob
import random
from collections import defaultdict

import numpy as np

from .config import (
    LABELS, LABEL_TO_IDX, NUM_CLASSES,
    UNKNOWN_MAPPED_CLASS,
    DATA_RAW_DIR, DATA_PROCESSED_DIR, BACKGROUND_NOISE_DIR,
    TRAIN_SPLIT, VAL_SPLIT,
    AUG_SEED,
)
from .audio import load_wav
from .mfcc import compute_mfcc
from .augment import Augmentor


# ─── public API ───────────────────────────────────────────────────────────────

def load_noise_clips(noise_dir: str = BACKGROUND_NOISE_DIR) -> list[np.ndarray]:
    """Load all WAV files from the noise directory into memory."""
    if not os.path.isdir(noise_dir):
        print(f"  [info] No noise dir at {noise_dir} — run 'make download-noise'")
        return []

    clips: list[np.ndarray] = []
    paths = glob.glob(os.path.join(noise_dir, "**/*.wav"), recursive=True)
    for p in sorted(paths):
        try:
            clips.append(load_wav(p))
        except Exception as e:
            print(f"  [warn] Skipping noise file {os.path.basename(p)}: {e}")

    print(f"  Loaded {len(clips)} noise clip(s)")
    return clips


def collect_files(data_dir: str = DATA_RAW_DIR) -> dict[str, list[str]]:
    """Scan data_dir for WAV files per class.

    Returns:
        dict mapping label name → sorted list of file paths.
        _unknown_/ files are mapped to UNKNOWN_MAPPED_CLASS (default: 'silence').
    """
    if not os.path.isdir(data_dir):
        raise FileNotFoundError(
            f"Dataset directory not found: {os.path.abspath(data_dir)}\n"
            "Create it and add WAV files, or run:\n"
            "  make prepare SRC=/path/to/your/wavs"
        )

    files: dict[str, list[str]] = {label: [] for label in LABELS}

    for label in LABELS:
        d = os.path.join(data_dir, label)
        if not os.path.isdir(d):
            print(f"  [warn] Missing directory: {d}")
            continue
        paths = sorted(glob.glob(os.path.join(d, "**/*.wav"), recursive=True))
        files[label] = paths

    # _unknown_/ maps to silence (improves rejection of out-of-vocabulary words)
    unknown_dir = os.path.join(data_dir, "_unknown_")
    if os.path.isdir(unknown_dir):
        extra = sorted(glob.glob(os.path.join(unknown_dir, "**/*.wav"), recursive=True))
        if extra:
            files[UNKNOWN_MAPPED_CLASS].extend(extra)
            print(f"  [info] _unknown_/: {len(extra)} files → mapped to '{UNKNOWN_MAPPED_CLASS}'")

    # Print per-class summary
    for label in LABELS:
        n = len(files[label])
        min_n = 500 if label == "silence" else 600
        status = "✓" if n >= min_n else f"⚠  need ≥{min_n}"
        print(f"  {label:10s}: {n:5d}  {status}")

    return files


# ingest_m4a.py emits  aug__<orig_basename>__<NNNN>.wav  for augmented copies;
# the double-underscore delimiter survives any safe characters present in the
# basename itself (which already had spaces/slashes replaced with single _).
_AUG_RE = re.compile(r"^aug__(.+)__\d+\.wav$", re.IGNORECASE)


def _group_key(path: str) -> str:
    """Return a key that ties augmented copies to their original recording.

    Both the converted original (`<base>.wav`) and its augmented siblings
    (`aug__<base>__NNNN.wav`) collapse to the same key so they always land in
    the same train/val/test split.
    """
    fname = os.path.basename(path)
    parent = os.path.dirname(path)
    m = _AUG_RE.match(fname)
    if m:
        return os.path.join(parent, m.group(1))
    return os.path.join(parent, os.path.splitext(fname)[0])


def build_splits(
    files: dict[str, list[str]],
    seed: int = 42,
) -> tuple[list[tuple[str, int]], list[tuple[str, int]], list[tuple[str, int]]]:
    """Stratified, group-aware train / val / test split.

    Augmented copies of the same recording (`aug__<base>__NNNN.wav`) are kept
    in the same split; otherwise the model trains on near-identical siblings
    of its own test samples and accuracy is silently inflated.
    """
    rng = random.Random(seed)
    train_items: list[tuple[str, int]] = []
    val_items:   list[tuple[str, int]] = []
    test_items:  list[tuple[str, int]] = []

    for label, paths in files.items():
        idx = LABEL_TO_IDX[label]
        if not paths:
            continue

        groups: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            groups[_group_key(p)].append(p)

        keys = sorted(groups.keys())
        rng.shuffle(keys)
        n = len(keys)

        # Always reserve at least 1 group each for val and test when possible
        # (the previous formulation collapsed to n_test=0 for n in {1, 2}).
        if n == 1:
            n_train, n_val, n_test = 1, 0, 0
        elif n == 2:
            n_train, n_val, n_test = 1, 0, 1
        elif n == 3:
            n_train, n_val, n_test = 1, 1, 1
        else:
            n_test  = max(1, int(round(n * (1.0 - TRAIN_SPLIT - VAL_SPLIT))))
            n_val   = max(1, int(round(n * VAL_SPLIT)))
            n_train = n - n_val - n_test
            if n_train < 1:
                n_train, n_val, n_test = 1, max(1, n - 2), n - 1 - max(1, n - 2)

        train_keys = keys[:n_train]
        val_keys   = keys[n_train : n_train + n_val]
        test_keys  = keys[n_train + n_val : n_train + n_val + n_test]

        for k in train_keys:
            train_items += [(p, idx) for p in groups[k]]
        for k in val_keys:
            val_items   += [(p, idx) for p in groups[k]]
        for k in test_keys:
            test_items  += [(p, idx) for p in groups[k]]

    rng.shuffle(train_items)
    return train_items, val_items, test_items


def _items_fingerprint(items: list[tuple[str, int]]) -> str:
    """8-char hash of the (path, label) list — invalidates cache when the
    dataset, the split seed, or the label order changes."""
    h = hashlib.sha256()
    for p, idx in items:
        h.update(p.encode("utf-8", "replace"))
        h.update(b"\0")
        h.update(str(idx).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()[:8]


def preprocess_and_cache(
    items: list[tuple[str, int]],
    split_name: str,
    augmentor: Augmentor | None = None,
    cache_dir: str = DATA_PROCESSED_DIR,
    rebuild: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute MFCC for all items; cache result to avoid recomputing.

    Cache filenames embed an 8-char fingerprint of the (path, label) list so
    adding/removing a recording, changing the split seed, or reordering
    LABELS forces a fresh recompute instead of silently returning stale
    features paired with the new label list.
    """
    os.makedirs(cache_dir, exist_ok=True)

    fp = _items_fingerprint(items)
    aug_suffix = f"_aug{AUG_SEED}" if augmentor is not None else ""
    cache_path = os.path.join(cache_dir, f"{split_name}_{fp}{aug_suffix}.npz")

    if not rebuild and os.path.exists(cache_path):
        print(f"  Loading cached {split_name} [{fp}] ({len(items)} items) …")
        data = np.load(cache_path)
        return data["X"].astype(np.float32), data["y"].astype(np.int32)

    print(f"  Computing MFCC for {len(items)} {split_name} samples …")
    X_list: list[np.ndarray] = []
    y_list: list[int] = []
    errors = 0

    for i, (path, label_idx) in enumerate(items):
        if i % 500 == 0 and i > 0:
            print(f"    {i}/{len(items)} ({errors} errors so far)")
        try:
            wav = load_wav(path)
            if augmentor is not None:
                wav = augmentor(wav)
            feat = compute_mfcc(wav)              # (40, 49) float32
            X_list.append(feat[..., np.newaxis])  # (40, 49, 1)
            y_list.append(label_idx)
        except Exception as e:
            errors += 1
            if errors <= 10:
                print(f"    [warn] {os.path.basename(path)}: {e}")

    if not X_list:
        raise RuntimeError(f"No samples could be processed for split '{split_name}'.")

    X = np.stack(X_list, axis=0).astype(np.float32)   # (N, 40, 49, 1)
    y = np.array(y_list, dtype=np.int32)               # (N,)

    np.savez_compressed(cache_path, X=X, y=y)
    print(f"  Cached → {cache_path}  (shape={X.shape}, errors={errors})")

    return X, y


def make_tf_dataset(
    X: np.ndarray,
    y: np.ndarray,
    batch_size: int,
    shuffle: bool = True,
):
    """Wrap numpy arrays in a prefetched tf.data.Dataset."""
    import tensorflow as tf
    ds = tf.data.Dataset.from_tensor_slices((X, y))
    if shuffle:
        ds = ds.shuffle(buffer_size=len(X), reshuffle_each_iteration=True)
    return ds.batch(batch_size).prefetch(tf.data.AUTOTUNE)
