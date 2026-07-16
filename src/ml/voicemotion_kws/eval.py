"""Evaluate trained model on test split.

Usage:
    python -m voicemotion_kws.eval
    python -m voicemotion_kws.eval --model models/best_model.h5
"""
from __future__ import annotations

import argparse
import os
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import tensorflow as tf

from .config import LABELS, MODELS_DIR, DATA_RAW_DIR, NUM_CLASSES, CONF_THRESHOLD
from .dataset import collect_files, build_splits, preprocess_and_cache, make_tf_dataset


def main(args: argparse.Namespace) -> None:
    if not os.path.exists(args.model):
        print(f"Error: model not found at '{args.model}'")
        print("Run 'make train' first.")
        return

    print(f"Loading model: {args.model}")
    model = tf.keras.models.load_model(args.model)

    print("Scanning dataset …")
    files = collect_files(args.data_dir)
    _, _, test_items = build_splits(files, seed=args.seed)
    print(f"Test split: {len(test_items)} samples")

    X_test, y_test = preprocess_and_cache(test_items, "test")
    test_ds = make_tf_dataset(X_test, y_test, batch_size=64, shuffle=False)

    # ── Keras accuracy ─────────────────────────────────────────────────────
    loss, acc = model.evaluate(test_ds, verbose=0)
    print(f"\nTest accuracy (float32 model): {acc * 100:.2f}%  (target ≥ 95%)")

    # ── Per-sample predictions ─────────────────────────────────────────────
    probs = model.predict(test_ds, verbose=0)   # (N, NUM_CLASSES) float32 softmax
    y_pred = np.argmax(probs, axis=1)
    y_conf = probs[np.arange(len(probs)), y_pred]

    # ── Confusion matrix ───────────────────────────────────────────────────
    cm = np.zeros((NUM_CLASSES, NUM_CLASSES), dtype=int)
    for t, p in zip(y_test, y_pred):
        cm[t, p] += 1

    print("\nConfusion matrix  (rows = true class, cols = predicted class)")
    header = f"{'':12s}" + "".join(f"{l:>10s}" for l in LABELS)
    print(header)
    for i, row in enumerate(cm):
        print(f"  {LABELS[i]:10s}" + "".join(f"{v:>10d}" for v in row))

    # ── Per-class accuracy ─────────────────────────────────────────────────
    print("\nPer-class accuracy:")
    for i, label in enumerate(LABELS):
        row_sum = cm[i].sum()
        if row_sum == 0:
            print(f"  {label:10s}: — (no test samples)")
            continue
        cls_acc = cm[i, i] / row_sum
        bar = "█" * int(cls_acc * 20)
        print(f"  {label:10s}: {cls_acc * 100:5.1f}%  {bar}  ({cm[i,i]}/{row_sum})")

    # ── Confidence distribution ────────────────────────────────────────────
    mask_correct = (y_pred == y_test)
    print(f"\nConfidence on correct predictions:   mean={y_conf[mask_correct].mean() * 100:.1f}%")
    print(f"Confidence on incorrect predictions: mean={y_conf[~mask_correct].mean() * 100:.1f}%")
    above_thresh = (y_conf >= CONF_THRESHOLD)
    tp = (above_thresh & mask_correct).sum()
    fp = (above_thresh & ~mask_correct).sum()
    fn = (~above_thresh & mask_correct).sum()
    print(f"\nWith conf threshold {CONF_THRESHOLD}:")
    print(f"  Accepted & correct  : {tp}")
    print(f"  Accepted & wrong    : {fp}  ← false executions")
    print(f"  Rejected (too low)  : {fn}  ← missed commands")

    if acc < 0.90:
        print("\n⚠  Accuracy < 90% — see SDD §12 degradation plan.")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model",    default=os.path.join(MODELS_DIR, "best_model.h5"))
    p.add_argument("--data-dir", default=DATA_RAW_DIR)
    p.add_argument("--seed",     type=int, default=42)
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
