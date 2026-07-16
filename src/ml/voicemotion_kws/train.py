"""Training entry point.

Usage (inside venv or Docker):
    python -m voicemotion_kws.train
    python -m voicemotion_kws.train --epochs 200 --n-ds-blocks 2
    python -m voicemotion_kws.train --rebuild-cache

Outputs:
    models/best_model.h5    best val-accuracy checkpoint
    models/last_model.h5    final epoch weights
    logs/<timestamp>/       TensorBoard logs
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import tensorflow as tf

from .config import (
    EPOCHS, BATCH_SIZE, LEARNING_RATE,
    LR_DECAY_STEPS, LR_DECAY_RATE, EARLY_STOPPING_PATIENCE,
    DATA_RAW_DIR, BACKGROUND_NOISE_DIR, MODELS_DIR, LOGS_DIR,
    LABELS, AUG_SEED,
)
from .dataset import (
    collect_files, build_splits,
    preprocess_and_cache, make_tf_dataset,
    load_noise_clips,
)
from .model import build_ds_cnn
from .augment import Augmentor


def main(args: argparse.Namespace) -> None:
    os.makedirs(MODELS_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)

    _configure_gpu()

    # ── 1. Scan dataset ────────────────────────────────────────────────────
    print("\n[1/5] Scanning dataset …")
    files = collect_files(args.data_dir)
    total_samples = sum(len(v) for v in files.values())
    _warn_low_counts(files)

    train_items, val_items, test_items = build_splits(files, seed=args.seed)
    print(f"  Split → train={len(train_items)}, val={len(val_items)}, test={len(test_items)}")

    # Auto-tune batch size for small datasets to ensure ≥2 batches per epoch
    effective_batch = min(args.batch_size, max(8, len(train_items) // 4))
    if effective_batch != args.batch_size:
        print(f"  Auto-adjusted batch size: {args.batch_size} → {effective_batch}")
    args.batch_size = effective_batch

    # Auto-select model size based on training set size
    if args.n_ds_blocks is None:
        args.n_ds_blocks = 2 if len(train_items) < 500 else 4
        print(f"  Auto-selected n_ds_blocks={args.n_ds_blocks} "
              f"({'small' if args.n_ds_blocks == 2 else 'full'} model)")

    # Auto-tune dropout for small datasets
    if args.dropout is None:
        samples_per_class = total_samples / max(len(files), 1)
        args.dropout = 0.4 if samples_per_class < 200 else 0.25
        print(f"  Auto-selected dropout={args.dropout}")

    # ── 2. Noise clips ─────────────────────────────────────────────────────
    # Online augmentation only makes sense if it varies per epoch. The MFCC
    # cache freezes whatever we pass through `augmentor` after a single pass,
    # so feeding shift/volume/noise here would just be a one-shot tweak we'd
    # then reuse for every epoch — no extra regularisation. The actual
    # variety comes from the 70× offline augmentation written by
    # ingest_m4a.py. We only apply online augmentation when real noise clips
    # are present (those add information not produced offline).
    print("\n[2/5] Loading background noise clips …")
    noise_clips = load_noise_clips(args.noise_dir)
    augmentor: Augmentor | None
    if noise_clips:
        augmentor = Augmentor(
            noise_clips=noise_clips,
            rng=np.random.default_rng(AUG_SEED),
        )
        print(f"  Using {len(noise_clips)} noise clip(s) for online augmentation.")
    else:
        augmentor = None
        print("  No noise clips — relying on offline augmentation only.")

    # ── 3. Preprocess / load cache ─────────────────────────────────────────
    print("\n[3/5] Preprocessing (or loading cache) …")
    X_train, y_train = preprocess_and_cache(
        train_items, "train", augmentor=augmentor, rebuild=args.rebuild_cache
    )
    X_val, y_val = preprocess_and_cache(
        val_items, "val", rebuild=args.rebuild_cache
    )
    X_test, y_test = preprocess_and_cache(
        test_items, "test", rebuild=args.rebuild_cache
    )

    train_ds = make_tf_dataset(X_train, y_train, args.batch_size, shuffle=True)
    val_ds   = make_tf_dataset(X_val,   y_val,   args.batch_size, shuffle=False)
    test_ds  = make_tf_dataset(X_test,  y_test,  args.batch_size, shuffle=False)

    # ── 4. Build model ─────────────────────────────────────────────────────
    print("\n[4/5] Building model …")
    model = build_ds_cnn(
        n_ds_blocks=args.n_ds_blocks,
        dropout_rate=args.dropout,
    )
    model.summary(line_length=80)

    lr_schedule = tf.keras.optimizers.schedules.ExponentialDecay(
        initial_learning_rate=args.lr,
        decay_steps=LR_DECAY_STEPS,
        decay_rate=LR_DECAY_RATE,
        staircase=True,
    )
    # Model outputs softmax probabilities → from_logits=False
    model.compile(
        optimizer=tf.keras.optimizers.Adam(lr_schedule),
        loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=False),
        metrics=["accuracy"],
    )

    run_name = datetime.now().strftime("%Y%m%d_%H%M%S")
    callbacks = [
        tf.keras.callbacks.ModelCheckpoint(
            filepath=os.path.join(MODELS_DIR, "best_model.h5"),
            monitor="val_accuracy",
            save_best_only=True,
            verbose=1,
        ),
        tf.keras.callbacks.EarlyStopping(
            monitor="val_accuracy",
            patience=EARLY_STOPPING_PATIENCE,
            restore_best_weights=True,
            verbose=1,
        ),
        tf.keras.callbacks.TensorBoard(
            log_dir=os.path.join(LOGS_DIR, run_name),
        ),
    ]

    # ── 5. Train ───────────────────────────────────────────────────────────
    print("\n[5/5] Training …")
    history = model.fit(
        train_ds,
        epochs=args.epochs,
        validation_data=val_ds,
        callbacks=callbacks,
    )

    model.save(os.path.join(MODELS_DIR, "last_model.h5"))

    # ── Final evaluation ───────────────────────────────────────────────────
    print("\n── Test set evaluation ──────────────────────────────────────────")
    loss, acc = model.evaluate(test_ds, verbose=0)
    best_val = max(history.history["val_accuracy"])
    print(f"Test  accuracy : {acc * 100:.2f}%   (target ≥ 95%)")
    print(f"Best val accuracy: {best_val * 100:.2f}%")

    if acc < 0.80:
        print("\n⚠  Accuracy < 80%. Likely causes with small dataset:")
        print("   • Run:  python scripts/ingest_m4a.py --augment 50  (more augmentation)")
        print("   • Record more samples and re-ingest")
    elif acc < 0.95:
        print("\n⚠  Below 95% target.  Options:")
        print("   • python -m voicemotion_kws.train --n-ds-blocks 2 --dropout 0.4 --epochs 300")
        print("   • Record more samples (target ≥30 originals per word)")

    print("\n── Next steps ───────────────────────────────────────────────────")
    print("  python -m voicemotion_kws.quantize   → int8 TFLite")
    print("  python -m voicemotion_kws.export     → model_kws.c")


# ─── helpers ──────────────────────────────────────────────────────────────────

def _configure_gpu() -> None:
    gpus = tf.config.list_physical_devices("GPU")
    if gpus:
        print(f"GPU(s): {[g.name for g in gpus]}")
        for g in gpus:
            tf.config.experimental.set_memory_growth(g, True)
    else:
        print("⚠  No GPU — training on CPU")


def _warn_low_counts(files: dict[str, list[str]]) -> None:
    for label in LABELS:
        n = len(files.get(label, []))
        min_n = 500 if label == "silence" else 600
        if n > 0 and n < min_n:
            print(f"  ⚠  '{label}': {n} samples (target ≥{min_n}; training will still run)")
        elif n == 0:
            print(f"  ✗  '{label}': 0 samples — this class will be missing!")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Train VoiceMotion DS-CNN KWS model")
    p.add_argument("--data-dir",      default=DATA_RAW_DIR)
    p.add_argument("--noise-dir",     default=BACKGROUND_NOISE_DIR)
    p.add_argument("--epochs",        type=int,   default=EPOCHS)
    p.add_argument("--batch-size",    type=int,   default=BATCH_SIZE)
    p.add_argument("--lr",            type=float, default=LEARNING_RATE)
    p.add_argument("--seed",          type=int,   default=42)
    p.add_argument("--n-ds-blocks",   type=int,   default=None,
                   help="DS-CNN block count (default: auto based on dataset size)")
    p.add_argument("--dropout",       type=float, default=None,
                   help="Dropout rate (default: auto based on dataset size)")
    p.add_argument("--rebuild-cache", action="store_true",
                   help="Discard cached MFCC and recompute everything")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
