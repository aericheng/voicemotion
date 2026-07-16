"""TFLite int8 full quantisation (SDD §9.4).

  converter.optimizations = [tf.lite.Optimize.DEFAULT]
  representative_dataset   = 200 balanced calibration samples
  inference_input_type     = tf.int8
  inference_output_type    = tf.int8

After conversion the script:
  1. Prints the TFLite input tensor quantisation params (scale, zero_point).
     Firmware mfcc.c MUST use these values to quantise float MFCC → int8 input.
  2. Evaluates post-quantisation accuracy on the held-out TEST set.
  3. Checks the model size against the 48 KB Flash hard limit (SDD §4.1 / config.MAX_TFLITE_SIZE_KB).

Usage:
    python -m voicemotion_kws.quantize
    python -m voicemotion_kws.quantize --model models/best_model.h5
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

from .config import (
    MODELS_DIR, TFLITE_PATH, DATA_RAW_DIR, MAX_TFLITE_SIZE_KB,
)
from .dataset import collect_files, build_splits, preprocess_and_cache


def main(args: argparse.Namespace) -> None:
    if not os.path.exists(args.model):
        print(f"Error: model not found at '{args.model}'")
        print("Run 'make train' first.")
        return

    print(f"Loading model: {args.model}")
    model = tf.keras.models.load_model(args.model)

    # ── Calibration dataset (200 samples per class, from train split) ──────
    # Seed MUST match train.py so calibration uses the same training items
    # the model was trained on, and the post-quant test set is the same one
    # train.py held out.
    print("\nBuilding calibration dataset …")
    files = collect_files(args.data_dir)
    train_items, _, test_items = build_splits(files, seed=args.seed)

    cal_items = _balanced_sample(train_items, n_per_class=200)
    X_cal, _ = preprocess_and_cache(cal_items, "calibration")
    print(f"  Calibration set: {len(X_cal)} samples")

    def representative_dataset_gen():
        for i in range(len(X_cal)):
            yield [X_cal[i : i + 1].astype(np.float32)]

    # ── TFLite int8 conversion ─────────────────────────────────────────────
    print("\nConverting to int8 TFLite …")
    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = representative_dataset_gen
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type  = tf.int8
    converter.inference_output_type = tf.int8

    tflite_model = converter.convert()

    os.makedirs(MODELS_DIR, exist_ok=True)
    with open(args.output, "wb") as f:
        f.write(tflite_model)

    size_kb = len(tflite_model) / 1024.0
    print(f"\nSaved: {args.output}  ({size_kb:.1f} KB)")

    if size_kb > MAX_TFLITE_SIZE_KB:
        print(f"⚠  {size_kb:.1f} KB exceeds {MAX_TFLITE_SIZE_KB} KB Flash budget (SDD §4.1)")
    else:
        print(f"✓  Fits Flash budget ({size_kb:.1f} KB / {MAX_TFLITE_SIZE_KB} KB)")

    # ── Print quantisation metadata for firmware ───────────────────────────
    print("\n── Firmware quantisation metadata ───────────────────────────────")
    _print_tensor_metadata(args.output)

    # ── Post-quantisation accuracy on TEST set (not calibration!) ─────────
    print("\n── Post-quantisation accuracy (test set) ────────────────────────")
    X_test, y_test = preprocess_and_cache(test_items, "test")
    acc = _eval_tflite(args.output, X_test, y_test)
    print(f"Test accuracy after int8 quantisation: {acc * 100:.2f}%  (target ≥ 95%)")

    if acc < 0.90:
        print("\n⚠  Accuracy degraded significantly after quantisation.")
        print("   Consider quantisation-aware training (QAT) for better results.")

    print("\n── Next step ────────────────────────────────────────────────────")
    print("  make export   → generate models/model_kws.c")


# ─── helpers ──────────────────────────────────────────────────────────────────

def _balanced_sample(
    items: list[tuple[str, int]], n_per_class: int
) -> list[tuple[str, int]]:
    """Return up to n_per_class items per label index."""
    from collections import defaultdict
    buckets: dict[int, list] = defaultdict(list)
    for item in items:
        buckets[item[1]].append(item)
    result: list[tuple[str, int]] = []
    for bucket in buckets.values():
        result.extend(bucket[:n_per_class])
    return result


def _print_tensor_metadata(tflite_path: str) -> None:
    """Print input/output quantisation params needed by firmware."""
    interp = tf.lite.Interpreter(model_path=tflite_path)
    interp.allocate_tensors()

    inp = interp.get_input_details()[0]
    out = interp.get_output_details()[0]

    inp_scale, inp_zp = inp["quantization"]
    out_scale, out_zp = out["quantization"]

    print(f"  Input  tensor: shape={inp['shape'].tolist()}  dtype={inp['dtype'].__name__}")
    print(f"    scale={inp_scale:.8f}  zero_point={inp_zp}")
    print(f"  Output tensor: shape={out['shape'].tolist()}  dtype={out['dtype'].__name__}")
    print(f"    scale={out_scale:.8f}  zero_point={out_zp}")
    print()
    print("  ► Firmware mfcc.c must quantise MFCC output using:")
    print(f"    int8_val = clip(round(float_mfcc / {inp_scale:.8f} + ({inp_zp})), -128, 127)")
    print()
    print("  ► Firmware kws_engine.c must dequantise confidence using:")
    print(f"    float_conf = (int8_out - ({out_zp})) * {out_scale:.8f}")


def _eval_tflite(
    tflite_path: str, X: np.ndarray, y: np.ndarray
) -> float:
    """Run TFLite interpreter on X and return accuracy vs y."""
    interp = tf.lite.Interpreter(model_path=tflite_path)
    interp.allocate_tensors()
    inp_det = interp.get_input_details()[0]
    out_det = interp.get_output_details()[0]

    inp_scale, inp_zp = inp_det["quantization"]

    if inp_scale <= 0:
        raise RuntimeError(
            f"TFLite input is not int8-quantised (scale={inp_scale}); "
            "quantisation step did not produce a fully-quantised model"
        )

    correct = 0
    n = len(X)
    for i in range(n):
        x_f32 = X[i : i + 1].astype(np.float32)
        x_int8 = np.round(x_f32 / inp_scale + inp_zp).clip(-128, 127).astype(np.int8)
        interp.set_tensor(inp_det["index"], x_int8)
        interp.invoke()
        out = interp.get_tensor(out_det["index"])   # int8 softmax probabilities
        if int(np.argmax(out)) == int(y[i]):
            correct += 1

    return correct / n


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model",    default=os.path.join(MODELS_DIR, "best_model.h5"))
    p.add_argument("--output",   default=TFLITE_PATH)
    p.add_argument("--data-dir", default=DATA_RAW_DIR)
    p.add_argument("--seed",     type=int, default=42,
                   help="Must match the seed train.py used (default: 42).")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
