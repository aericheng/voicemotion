"""Three-way eval: v0.8 baseline / v0.9 (silence only) / v0.10 (silence+kw).

Adds a labeled venue eval set (venue_record_eval/) on top of:
  - 10-OOV holdout (false-fire)
  - Threshold sweep

Filename convention in venue_record_eval/:
  <keyword>_venue_<idx>.m4a  e.g. grasp_venue_007.m4a

Usage (from src/ml/):
  python scripts/eval_v10_3way.py
"""
from __future__ import annotations

import os
os.environ.setdefault("KERAS_BACKEND", "torch")

import argparse
import glob
import multiprocessing as mp
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import LABELS, NUM_CLASSES, SAMPLE_RATE, N_SAMPLES
from voicemotion_kws.audio import _fix_length
from voicemotion_kws.mfcc import compute_mfcc

LABEL_TO_IDX = {l: i for i, l in enumerate(LABELS)}
KEYWORD_IDX = set(range(5))
SILENCE_IDX = 5

VENUE_EVAL_RE = re.compile(r"^(grasp|release|point|stop|demo)_venue_\d+\.m4a$")


def _load_m4a(m4a_path: str) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav = tmp.name
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-i", m4a_path, "-ac", "1", "-ar", str(SAMPLE_RATE),
                        "-acodec", "pcm_f32le", wav], check=True)
        y, _ = sf.read(wav, dtype="float32")
        return _fix_length(y, N_SAMPLES)
    finally:
        try:
            os.unlink(wav)
        except FileNotFoundError:
            pass


def _mfcc_one(args_tuple):
    path, label = args_tuple
    try:
        y = _load_m4a(path)
        x = compute_mfcc(y).astype(np.float32)[..., None]   # (40, 49, 1)
        return path, label, x
    except Exception as e:
        return path, label, None


def parallel_mfcc(items: list[tuple[str, int]], n_workers: int = 8):
    with mp.Pool(n_workers) as pool:
        out = pool.map(_mfcc_one, items)
    Xs, ys, paths = [], [], []
    for path, lbl, x in out:
        if x is None:
            print(f"  [skip-mfcc] {path}", file=sys.stderr)
            continue
        Xs.append(x); ys.append(lbl); paths.append(path)
    return (np.stack(Xs) if Xs else np.zeros((0, 40, 49, 1), np.float32),
            np.array(ys, dtype=np.int64), paths)


def gpu_predict(model, X, batch_size: int = 256) -> np.ndarray:
    import torch
    if torch.cuda.is_available():
        for v in model.weights:
            val = v.value if hasattr(v, "value") else v
            if isinstance(val, torch.Tensor) and not val.is_cuda:
                val.data = val.data.cuda()
    out = []
    for i in range(0, len(X), batch_size):
        batch = X[i:i + batch_size]
        x = torch.from_numpy(batch.astype(np.float32))
        if torch.cuda.is_available():
            x = x.cuda()
        with torch.no_grad():
            p = model(x)
        if hasattr(p, "detach"):
            p = p.detach().cpu().numpy()
        else:
            p = np.asarray(p)
        out.append(p)
    return np.concatenate(out, axis=0)


def collect_venue_eval(eval_dir: str) -> list[tuple[str, int]]:
    """Read venue_record_eval/, parse keyword from filename."""
    items = []
    for m4a in sorted(glob.glob(os.path.join(eval_dir, "*.m4a"))):
        fname = os.path.basename(m4a)
        m = VENUE_EVAL_RE.match(fname)
        if not m:
            print(f"  [warn] non-conforming name skipped: {fname}", file=sys.stderr)
            continue
        kw = m.group(1)
        items.append((m4a, LABEL_TO_IDX[kw]))
    return items


def collect_holdout(holdout_dir: str) -> list[tuple[str, int]]:
    items = []
    for m4a in sorted(glob.glob(os.path.join(holdout_dir, "*.m4a"))):
        items.append((m4a, -1))
    return items


def evaluate_model(model_path: str, X_holdout, X_venue_eval, y_venue_eval,
                   thresholds: list[float]) -> dict:
    """Load model, run inference, return metrics dict per threshold."""
    print(f"\n>>> Loading {model_path}")
    import keras
    model = keras.models.load_model(model_path, compile=False)

    probs_holdout   = gpu_predict(model, X_holdout)   if len(X_holdout)   else None
    probs_venue     = gpu_predict(model, X_venue_eval) if len(X_venue_eval) else None

    res = {}
    for thresh in thresholds:
        # 10-OOV holdout false-fire
        if probs_holdout is not None and len(probs_holdout):
            pred = np.argmax(probs_holdout, axis=1)
            conf = probs_holdout[np.arange(len(pred)), pred]
            ff_holdout = float((np.isin(pred, list(KEYWORD_IDX)) &
                                 (conf >= thresh)).mean())
        else:
            ff_holdout = 0.0

        # Venue eval keyword recall (per-class + overall)
        per_class = {}
        overall_correct = 0
        overall_total = 0
        if probs_venue is not None and len(probs_venue):
            pred = np.argmax(probs_venue, axis=1)
            conf = probs_venue[np.arange(len(pred)), pred]
            for kw_idx in KEYWORD_IDX:
                mask = (y_venue_eval == kw_idx)
                n = int(mask.sum())
                if n == 0:
                    per_class[LABELS[kw_idx]] = (0, 0)
                    continue
                # recall = correct + accepted
                correct = (pred[mask] == kw_idx) & (conf[mask] >= thresh)
                per_class[LABELS[kw_idx]] = (int(correct.sum()), n)
                overall_correct += int(correct.sum())
                overall_total += n
        venue_recall_overall = (overall_correct / overall_total) if overall_total else 0.0

        # Venue eval miss-as-silence rate (kw classified as silence)
        if probs_venue is not None and len(probs_venue):
            pred = np.argmax(probs_venue, axis=1)
            sil_miss = float((pred == SILENCE_IDX).mean())  # all venue items are kw
            kw_miss_low_conf = float(((pred != SILENCE_IDX) &
                                       (probs_venue[np.arange(len(pred)), pred] < thresh)).mean())
        else:
            sil_miss = kw_miss_low_conf = 0.0

        res[thresh] = {
            "ff_holdout":      ff_holdout,
            "venue_recall":    venue_recall_overall,
            "venue_per_class": per_class,
            "venue_sil_miss":  sil_miss,
            "venue_lowconf_miss": kw_miss_low_conf,
        }

    # Free model
    del model
    import gc; gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout-dir",   default="../../recorder_labeled_holdout")
    ap.add_argument("--venue-eval",    default="../../venue_record_eval")
    ap.add_argument("--n-workers",     type=int, default=8)
    ap.add_argument("--models", nargs="+", default=[
        "models/best_model_v08_distilled.h5",
        "models/best_model_v09.h5",
        "models/best_model_v10.h5",
    ])
    args = ap.parse_args()

    # ── Load eval data once ────────────────────────────────────────────────
    print("[1/2] Loading 10-OOV holdout")
    holdout_items = collect_holdout(args.holdout_dir)
    print(f"  items: {len(holdout_items)}")
    t0 = time.time()
    X_holdout, _, _ = parallel_mfcc(holdout_items, n_workers=args.n_workers)
    print(f"  parallel MFCC: {time.time()-t0:.1f}s, X shape: {X_holdout.shape}")

    print("\n[2/2] Loading venue_record_eval (labeled)")
    eval_items = collect_venue_eval(args.venue_eval)
    print(f"  items: {len(eval_items)}")
    eval_class_counts = Counter(LABELS[idx] for _, idx in eval_items)
    print(f"  per-class: {dict(eval_class_counts)}")
    t0 = time.time()
    X_eval, y_eval, _ = parallel_mfcc(eval_items, n_workers=args.n_workers)
    print(f"  parallel MFCC: {time.time()-t0:.1f}s, X shape: {X_eval.shape}")

    # ── Run each model ──────────────────────────────────────────────────────
    thresholds = [0.85, 0.90, 0.92, 0.95, 0.98]
    all_results = {}
    for m in args.models:
        if not os.path.exists(m):
            print(f"\n[warn] Skipping missing model: {m}")
            continue
        all_results[m] = evaluate_model(m, X_holdout, X_eval, y_eval, thresholds)

    # ── 3-way comparison table ─────────────────────────────────────────────
    print()
    print("=" * 120)
    print("3-WAY COMPARISON — false-fire on 10-OOV holdout / kw recall on 51 venue eval")
    print("=" * 120)
    model_short = {
        "models/best_model_v08_distilled.h5": "v0.8",
        "models/best_model_v09.h5":           "v0.9 (silence)",
        "models/best_model_v10.h5":           "v0.10 (sil+kw)",
    }
    for thresh in thresholds:
        print(f"\n--- Threshold {thresh} ---")
        print(f"{'model':>20s}  {'ff_holdout':>11s}  "
              f"{'venue_recall':>13s}  {'sil_miss':>9s}  {'lowconf_miss':>13s}")
        for m, r in all_results.items():
            row = r[thresh]
            sname = model_short.get(m, os.path.basename(m))
            print(f"{sname:>20s}  {row['ff_holdout']*100:>10.1f}%  "
                  f"{row['venue_recall']*100:>12.1f}%  "
                  f"{row['venue_sil_miss']*100:>8.1f}%  "
                  f"{row['venue_lowconf_miss']*100:>12.1f}%")

    # ── Per-class recall on venue_record_eval at threshold 0.85 + 0.92 ────
    for thresh in (0.85, 0.92):
        print(f"\n--- Per-class venue eval recall @ threshold {thresh} ---")
        # header
        header = f"{'model':>20s}"
        for kw in ("grasp", "release", "point", "stop", "demo"):
            header += f"  {kw:>10s}"
        print(header)
        for m, r in all_results.items():
            sname = model_short.get(m, os.path.basename(m))
            row = f"{sname:>20s}"
            for kw in ("grasp", "release", "point", "stop", "demo"):
                correct, n = r[thresh]["venue_per_class"].get(kw, (0, 0))
                pct = 100.0 * correct / max(n, 1)
                row += f"  {correct}/{n} ({pct:.0f}%)".rjust(13)[:13].rjust(13)
            print(row)


if __name__ == "__main__":
    main()
