"""Fast multi-threshold eval of v0.8 — uses 8-core parallel MFCC + RTX 5090 GPU.

Tests:
  1. Held-out test split (~10% of recorder_labeled_v2 groups, post-relabel) — keyword acc
  2. recorder_labeled_holdout (10 OOV) — false-fire
  3. venue_record (247 Taipei Dome) — venue prediction distribution

Sweeps thresholds [0.85, 0.90, 0.92, 0.95, 0.98] in a single run so we can see
how the firmware threshold change (0.85 -> 0.92) actually affects false-fire.

Why this script exists separately from eval_robust.py:
  - eval_robust.py uses tf.lite.Interpreter (CPU-only) + sequential per-sample
    MFCC.  Slow (~10 min/SNR).
  - This script: Keras 3 + PyTorch backend (GPU inference), multiprocessing.Pool
    for MFCC.  ~3 min total for test+holdout+venue.

Usage (from src/ml/):
    python scripts/eval_v08_quick.py
"""
from __future__ import annotations

import os
# CRITICAL: set BEFORE keras import so we get torch backend (works on RTX 5090)
os.environ.setdefault("KERAS_BACKEND", "torch")

import argparse
import glob
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import LABELS, NUM_CLASSES, SAMPLE_RATE, N_SAMPLES
from voicemotion_kws.audio import _fix_length
from voicemotion_kws.mfcc import compute_mfcc
from voicemotion_kws.dataset import _group_key

LABEL_TO_IDX = {l: i for i, l in enumerate(LABELS)}
KEYWORD_IDX = set(range(5))   # grasp/release/point/stop/demo
SILENCE_IDX = 5


def parse_label(name: str) -> str | None:
    n = name.lower()
    for l in list(LABELS) + ["unknown"]:
        if n.startswith(l + "_") or n.startswith(l + " "):
            return l
    return None


def _load_audio_to_1sec(path: str) -> np.ndarray | None:
    """Load any audio file → 16k mono float32 of length N_SAMPLES."""
    try:
        if path.lower().endswith(".m4a"):
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                tmp = f.name
            try:
                r = subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", path,
                     "-ar", str(SAMPLE_RATE), "-ac", "1", "-sample_fmt", "s16", tmp],
                    capture_output=True, text=True)
                if r.returncode != 0:
                    return None
                y, _ = sf.read(tmp, dtype="float32", always_2d=False)
            finally:
                try: os.remove(tmp)
                except OSError: pass
        else:
            y, sr = sf.read(path, dtype="float32", always_2d=False)
            if sr != SAMPLE_RATE:
                from scipy.signal import resample
                y = resample(y, int(round(len(y) * SAMPLE_RATE / sr))).astype(np.float32)

        if y is None or len(y) == 0:
            return None
        if y.ndim > 1:
            y = y.mean(axis=1)
        return _fix_length(y.astype(np.float32), N_SAMPLES)
    except Exception:
        return None


def _worker(item):
    path, label_idx = item
    y = _load_audio_to_1sec(path)
    if y is None:
        return None
    try:
        feat = compute_mfcc(y)[..., np.newaxis].astype(np.float32)
        return (feat, label_idx)
    except Exception:
        return None


def parallel_mfcc(items: list, n_workers: int = 8) -> tuple:
    """items = list of (path, label_idx).  Returns (X, y, kept_paths)."""
    with mp.Pool(n_workers) as pool:
        results = list(pool.imap(_worker, items, chunksize=16))

    keep = [(items[i][0], r[0], r[1]) for i, r in enumerate(results) if r is not None]
    if not keep:
        return np.zeros((0, 40, 49, 1), np.float32), np.zeros((0,), np.int32), []
    paths = [k[0] for k in keep]
    X = np.stack([k[1] for k in keep]).astype(np.float32)
    y = np.array([k[2] for k in keep], dtype=np.int32)
    return X, y, paths


def gpu_predict(model, X: np.ndarray, batch_size: int = 256) -> np.ndarray:
    """Run inference on GPU (Keras 3 + torch backend)."""
    import torch

    if torch.cuda.is_available():
        # Move model parameters to CUDA (Keras 3 + torch keeps weights as torch
        # tensors with .value accessor).
        for v in model.weights:
            val = v.value if hasattr(v, "value") else v
            if isinstance(val, torch.Tensor) and not val.is_cuda:
                val.data = val.data.cuda()

    out = np.zeros((len(X), NUM_CLASSES), dtype=np.float32)
    for start in range(0, len(X), batch_size):
        end = min(start + batch_size, len(X))
        x = torch.from_numpy(X[start:end])
        if torch.cuda.is_available():
            x = x.cuda()
        with torch.no_grad():
            o = model(x, training=False)
        if hasattr(o, "detach"):
            o = o.detach().cpu().numpy()
        else:
            o = np.asarray(o)
        out[start:end] = o
    return out


def main(args):
    import keras
    import torch

    print(f"Keras: {keras.__version__}, backend: {keras.backend.backend()}")
    print(f"Torch: {torch.__version__}, CUDA: {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        print(f"GPU:   {torch.cuda.get_device_name(0)}")

    # ── Load model ───────────────────────────────────────────────────────
    t0 = time.time()
    print(f"\nLoading {args.model} ...")
    model = keras.models.load_model(args.model, compile=False)
    print(f"  loaded in {time.time()-t0:.1f}s, params: {model.count_params():,}")

    # ── 1. Test split: 10% held-out groups from recorder_labeled_v2 ─────
    print("\n[1/3] Test split from recorder_labeled_v2 (post-relabel)")
    import random
    rng = random.Random(args.seed)

    # Collect items by label
    all_items = []
    for m4a in sorted(glob.glob(os.path.join(args.recordings_dir, "*.m4a"))):
        lbl = parse_label(os.path.basename(m4a))
        if lbl is None:
            continue
        idx = LABEL_TO_IDX["silence"] if lbl == "unknown" else LABEL_TO_IDX[lbl]
        all_items.append((m4a, idx, lbl))

    # Group by group_key, then split groups 75/15/10 (matches dataset.build_splits)
    groups_by_label = defaultdict(lambda: defaultdict(list))
    for m4a, idx, lbl in all_items:
        gkey = _group_key(m4a)
        groups_by_label[lbl][gkey].append((m4a, idx))

    test_items = []
    for lbl, groups in groups_by_label.items():
        keys = sorted(groups.keys())
        rng.shuffle(keys)
        n = len(keys)
        n_test = max(1, int(round(n * 0.10)))
        for k in keys[-n_test:]:
            test_items.extend(groups[k])

    print(f"  Test items (originals only, no augments): {len(test_items)}")
    t0 = time.time()
    X_test, y_test, _ = parallel_mfcc(test_items, n_workers=args.n_workers)
    print(f"  parallel MFCC: {time.time()-t0:.1f}s on {args.n_workers} workers, "
          f"X shape: {X_test.shape}")

    # ── 2. Holdout (10 OOV) ─────────────────────────────────────────────
    print("\n[2/3] Holdout (10 OOV)")
    holdout_items = []
    for m4a in sorted(glob.glob(os.path.join(args.holdout_dir, "*.m4a"))):
        holdout_items.append((m4a, SILENCE_IDX))
    print(f"  items: {len(holdout_items)}")
    if holdout_items:
        t0 = time.time()
        X_holdout, _, _ = parallel_mfcc(holdout_items, n_workers=args.n_workers)
        print(f"  parallel MFCC: {time.time()-t0:.1f}s, X shape: {X_holdout.shape}")
    else:
        X_holdout = np.zeros((0, 40, 49, 1), np.float32)

    # ── 3. Venue recordings (Taipei Dome) ───────────────────────────────
    print("\n[3/3] Venue recordings")
    venue_items = []
    for m4a in sorted(glob.glob(os.path.join(args.venue_dir, "*.m4a"))):
        venue_items.append((m4a, -1))   # ground truth unknown
    print(f"  items: {len(venue_items)}")
    if venue_items:
        t0 = time.time()
        X_venue, _, venue_paths = parallel_mfcc(venue_items, n_workers=args.n_workers)
        print(f"  parallel MFCC: {time.time()-t0:.1f}s, X shape: {X_venue.shape}")
    else:
        X_venue = np.zeros((0, 40, 49, 1), np.float32)
        venue_paths = []

    # ── GPU inference on all three sets ─────────────────────────────────
    print("\n=== GPU inference ===")
    t0 = time.time()
    probs_test    = gpu_predict(model, X_test)    if len(X_test)    else None
    probs_holdout = gpu_predict(model, X_holdout) if len(X_holdout) else None
    probs_venue   = gpu_predict(model, X_venue)   if len(X_venue)   else None
    print(f"  total inference: {time.time()-t0:.1f}s")

    # ── Threshold sweep ─────────────────────────────────────────────────
    thresholds = [0.85, 0.90, 0.92, 0.95, 0.98]
    print()
    print("=" * 110)
    print("v0.8 THRESHOLD SWEEP — test acc / silence recall / false-fire on holdout / venue dist")
    print("=" * 110)
    print(f"  {'thresh':>7s}  {'test_acc':>9s}  "
          f"{'sil_rec':>8s}  {'kw_rec':>7s}  "
          f"{'kw_miss':>8s}  "
          f"{'ff_holdout':>11s}  "
          f"{'ff_venue':>9s}  {'kw%_venue':>10s}")

    for thresh in thresholds:
        # Test
        if probs_test is not None and len(probs_test):
            pred = np.argmax(probs_test, axis=1)
            conf = probs_test[np.arange(len(pred)), pred]
            accepted = conf >= thresh
            correct  = (pred == y_test)

            kw_mask  = np.isin(y_test, list(KEYWORD_IDX))
            sil_mask = (y_test == SILENCE_IDX)
            # accuracy = predicted correctly AND accepted (firmware would fire)
            full_acc  = (correct & (accepted | (pred == SILENCE_IDX))).mean()
            kw_acc    = (correct[kw_mask] & accepted[kw_mask]).mean() if kw_mask.any() else 0
            sil_acc   = (correct[sil_mask]).mean() if sil_mask.any() else 0
            # keyword "missed": true keyword but conf < thresh
            kw_missed = (kw_mask & ~accepted).sum() / max(kw_mask.sum(), 1)
        else:
            full_acc = kw_acc = sil_acc = kw_missed = 0

        # Holdout false-fire (we WANT model to NOT fire keyword on these)
        if probs_holdout is not None and len(probs_holdout):
            pred_h = np.argmax(probs_holdout, axis=1)
            conf_h = probs_holdout[np.arange(len(pred_h)), pred_h]
            ff_holdout = (np.isin(pred_h, list(KEYWORD_IDX)) &
                          (conf_h >= thresh)).mean()
        else:
            ff_holdout = 0

        # Venue: ground truth unknown but we can see prediction distribution
        if probs_venue is not None and len(probs_venue):
            pred_v = np.argmax(probs_venue, axis=1)
            conf_v = probs_venue[np.arange(len(pred_v)), pred_v]
            ff_venue = (np.isin(pred_v, list(KEYWORD_IDX)) &
                        (conf_v >= thresh)).mean()
            kw_pct_venue = np.isin(pred_v, list(KEYWORD_IDX)).mean()
        else:
            ff_venue = kw_pct_venue = 0

        print(f"  {thresh:>7.2f}  {full_acc*100:>8.2f}%  "
              f"{sil_acc*100:>7.1f}%  {kw_acc*100:>6.1f}%  "
              f"{kw_missed*100:>7.1f}%  "
              f"{ff_holdout*100:>10.1f}%  "
              f"{ff_venue*100:>8.1f}%  {kw_pct_venue*100:>9.1f}%")

    # ── Detailed venue prediction distribution ─────────────────────────
    if probs_venue is not None and len(probs_venue):
        print()
        print("Venue prediction distribution (any confidence):")
        pred_v = np.argmax(probs_venue, axis=1)
        for i, lbl in enumerate(LABELS):
            n = (pred_v == i).sum()
            pct = n / len(pred_v) * 100
            print(f"  {lbl:10s}: {n:4d}  ({pct:5.1f}%)")

        # Confidence stats
        conf_v = np.max(probs_venue, axis=1)
        print(f"\nVenue top-1 confidence: mean={conf_v.mean():.3f}  "
              f"median={np.median(conf_v):.3f}  "
              f"≥0.85: {(conf_v >= 0.85).sum()}  ≥0.92: {(conf_v >= 0.92).sum()}  "
              f"≥0.95: {(conf_v >= 0.95).sum()}")


def _parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="models/best_model_v08_distilled.h5")
    p.add_argument("--recordings-dir", default="../../recorder_labeled_v2")
    p.add_argument("--holdout-dir",    default="../../recorder_labeled_holdout")
    p.add_argument("--venue-dir",      default="../../venue_record")
    p.add_argument("--n-workers",      type=int, default=8)
    p.add_argument("--seed",           type=int, default=42)
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
