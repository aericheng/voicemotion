"""Single-file inference — test the TFLite model on one WAV before flashing.

Usage:
    python -m voicemotion_kws.infer path/to/test.wav
    python -m voicemotion_kws.infer path/to/test.wav --label grasp
    python -m voicemotion_kws.infer data/raw/grasp/001.wav --label grasp

Outputs:
    Predicted : GRASP  (confidence: 97.3%)
    Expected  : GRASP  ✓
    Top-3:
      GRASP   97.3%
      RELEASE  1.8%
      STOP     0.6%

Use this to:
  1. Sanity-check a recording before bulk training.
  2. Verify the model BEFORE flashing (PC TFLite should match on-device TFLM).
  3. Debug a specific file that the model misclassifies.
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
    TFLITE_PATH, IDX_TO_LABEL, LABEL_TO_IDX, CONF_THRESHOLD, NUM_CLASSES,
)
from .audio import load_wav
from .mfcc import compute_mfcc


def infer_wav(tflite_path: str, wav_path: str) -> tuple[str, float, np.ndarray]:
    """Run TFLite inference on one WAV file.

    Returns:
        (predicted_label, confidence, all_probabilities_float32)
    """
    if not os.path.exists(tflite_path):
        raise FileNotFoundError(
            f"TFLite model not found: {tflite_path}\n"
            "Run 'make quantize' first."
        )
    if not os.path.exists(wav_path):
        raise FileNotFoundError(f"WAV file not found: {wav_path}")

    # Preprocess
    y = load_wav(wav_path)
    feat = compute_mfcc(y)                       # (40, 49) float32
    x_f32 = feat[np.newaxis, ..., np.newaxis]    # (1, 40, 49, 1)

    # Quantise input using TFLite model's calibrated scale
    interp = tf.lite.Interpreter(model_path=tflite_path)
    interp.allocate_tensors()
    inp_det = interp.get_input_details()[0]
    out_det = interp.get_output_details()[0]

    inp_scale, inp_zp = inp_det["quantization"]
    out_scale, out_zp = out_det["quantization"]

    if inp_scale <= 0 or out_scale <= 0:
        raise RuntimeError(
            f"TFLite model is not int8-quantised (inp_scale={inp_scale}, "
            f"out_scale={out_scale}); re-run 'make quantize' to produce a "
            "fully int8-quantised model"
        )

    x_int8 = np.round(x_f32 / inp_scale + inp_zp).clip(-128, 127).astype(np.int8)

    interp.set_tensor(inp_det["index"], x_int8)
    interp.invoke()

    # Dequantise output → float probabilities [0, 1]
    out_int8 = interp.get_tensor(out_det["index"])[0]     # (6,) int8
    probs = (out_int8.astype(np.float32) - out_zp) * out_scale

    pred_idx = int(np.argmax(probs))
    confidence = float(probs[pred_idx])
    label = IDX_TO_LABEL[pred_idx]

    if confidence < CONF_THRESHOLD:
        label = "unknown"

    return label, confidence, probs


def main(args: argparse.Namespace) -> None:
    label, conf, probs = infer_wav(args.model, args.wav)

    print(f"\nFile: {args.wav}")
    print(f"Predicted : {label.upper():10s}  (confidence: {conf * 100:.1f}%)")

    if args.label:
        expected = args.label.lower()
        match = "✓" if label == expected or (label == "unknown" and expected not in LABEL_TO_IDX) else "✗"
        print(f"Expected  : {expected.upper():10s}  {match}")

    print(f"\nTop-{min(3, NUM_CLASSES)} predictions:")
    sorted_idx = np.argsort(probs)[::-1]
    for i in range(min(3, NUM_CLASSES)):
        idx = sorted_idx[i]
        bar = "█" * int(probs[idx] * 30)
        print(f"  {IDX_TO_LABEL[idx]:10s}  {probs[idx] * 100:5.1f}%  {bar}")

    print(f"\nConf threshold: {CONF_THRESHOLD} — "
          + ("would EXECUTE command" if conf >= CONF_THRESHOLD else "would return UNKNOWN"))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Single-file VoiceMotion inference")
    p.add_argument("wav",            help="Path to input WAV file (any sample rate, auto-resampled)")
    p.add_argument("--model",        default=TFLITE_PATH)
    p.add_argument("--label", "-l",  default=None,
                   help="Expected label (for pass/fail check)")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
