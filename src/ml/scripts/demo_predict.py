"""Demo: predict every original m4a in recorder_labeled/ and report
whether the model gets the label right.

Usage:
    python scripts/demo_predict.py
    python scripts/demo_predict.py --src ../../recorder_labeled --model models/model.tflite
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import soundfile as sf
import tensorflow as tf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import (
    LABELS, TFLITE_PATH, CONF_THRESHOLD, SAMPLE_RATE, N_SAMPLES,
)
from voicemotion_kws.audio import _fix_length
from voicemotion_kws.mfcc import compute_mfcc


def load_m4a(path: str) -> np.ndarray | None:
    """ffmpeg -> 16 kHz mono float32, then peak-energy 1 s crop (matches ingest)."""
    if shutil.which("ffmpeg") is None:
        print("error: ffmpeg not on PATH", file=sys.stderr)
        sys.exit(1)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav_path = f.name
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", path,
             "-ar", str(SAMPLE_RATE), "-ac", "1", "-sample_fmt", "s16", wav_path],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            print(f"  [warn] ffmpeg failed for {os.path.basename(path)}")
            return None
        data, _ = sf.read(wav_path, dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = data.mean(axis=1)
        return _fix_length(data, N_SAMPLES)
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass


def parse_label(filename: str) -> str | None:
    base = os.path.splitext(os.path.basename(filename))[0].lower()
    for lbl in LABELS + ["unknown"]:
        if base.startswith(lbl + "_") or base.startswith(lbl + " "):
            return lbl
    return None


def main(args: argparse.Namespace) -> None:
    if not os.path.exists(args.model):
        print(f"error: model not found: {args.model}")
        print("       run 'python -m voicemotion_kws.quantize' first")
        sys.exit(1)
    if not os.path.isdir(args.src):
        print(f"error: source dir not found: {args.src}")
        sys.exit(1)

    interp = tf.lite.Interpreter(model_path=args.model)
    interp.allocate_tensors()
    inp = interp.get_input_details()[0]
    out = interp.get_output_details()[0]
    inp_scale, inp_zp = inp["quantization"]
    out_scale, out_zp = out["quantization"]

    files = sorted(
        glob.glob(os.path.join(args.src, "*.m4a")) +
        glob.glob(os.path.join(args.src, "*.wav"))
    )
    if not files:
        print(f"no audio files found in {args.src}")
        sys.exit(1)

    # buckets per label, plus an "unknown / unlabelled" bucket
    summary: dict[str, dict[str, int]] = {l: {"total": 0, "correct": 0, "unsure": 0} for l in LABELS}
    summary["unknown"] = {"total": 0, "correct": 0, "unsure": 0}
    rows = []

    for path in files:
        true = parse_label(path)
        if true is None:
            continue
        y = load_m4a(path)
        if y is None:
            continue

        feat = compute_mfcc(y)[..., np.newaxis][np.newaxis, ...].astype(np.float32)
        if inp_scale > 0:
            x = np.round(feat / inp_scale + inp_zp).clip(-128, 127).astype(np.int8)
        else:
            x = feat.astype(np.int8)
        interp.set_tensor(inp["index"], x)
        interp.invoke()
        o = interp.get_tensor(out["index"])[0]
        probs = (o.astype(np.float32) - out_zp) * out_scale
        pred_idx = int(np.argmax(probs))
        pred = LABELS[pred_idx]
        conf = float(probs[pred_idx])

        # firmware behaviour: below threshold -> reject
        accepted = conf >= CONF_THRESHOLD
        # match if label correct AND above threshold
        # ("unknown" label files match if rejected, since they're OOV)
        if true == "unknown":
            ok = not accepted
            verdict = "ok-rejected" if ok else f"FALSE-FIRE -> {pred}"
        else:
            if not accepted:
                ok = False
                verdict = f"rejected (would miss command)"
            elif pred == true:
                ok = True
                verdict = "ok"
            else:
                ok = False
                verdict = f"WRONG -> {pred}"

        bucket = true
        summary[bucket]["total"] += 1
        if ok:
            summary[bucket]["correct"] += 1
        if accepted is False and true != "unknown":
            summary[bucket]["unsure"] += 1

        rows.append((true, pred, conf, accepted, ok, os.path.basename(path), verdict))

    # ─── per-file table ───────────────────────────────────────────────────
    print("=" * 100)
    print(f"{'true':9s}  {'pred':9s}  {'conf':>5s}  {'thr':>4s}  {'verdict':22s}  filename")
    print("-" * 100)
    for true, pred, conf, accepted, ok, fn, verdict in rows:
        mark = "OK " if ok else "FAIL"
        thr  = "yes" if accepted else "no"
        print(f"  {mark}  {true:9s}  {pred:9s}  {conf*100:4.0f}%  {thr:>4s}  {verdict:22s}  {fn[:50]}")

    # ─── summary table ────────────────────────────────────────────────────
    print()
    print("=" * 100)
    print(f"{'class':10s}  {'samples':>8s}  {'correct':>8s}  {'rejected':>9s}  {'accuracy':>9s}")
    print("-" * 60)
    grand_total = 0
    grand_correct = 0
    for lbl in LABELS + ["unknown"]:
        s = summary[lbl]
        if s["total"] == 0:
            continue
        acc = 100.0 * s["correct"] / s["total"]
        print(f"  {lbl:10s}  {s['total']:8d}  {s['correct']:8d}  {s['unsure']:9d}  {acc:8.1f}%")
        grand_total += s["total"]
        grand_correct += s["correct"]
    print("-" * 60)
    overall = 100.0 * grand_correct / max(grand_total, 1)
    print(f"  {'overall':10s}  {grand_total:8d}  {grand_correct:8d}  {'':9s}  {overall:8.1f}%")
    print()
    if overall >= 90:
        print(f"  Demo verdict: model behaves correctly on the original recordings ({overall:.1f}%).")
    else:
        print(f"  Demo verdict: model accuracy below 90% on originals - investigate.")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--src",   default="../../recorder_labeled",
                   help="directory containing labelled m4a/wav files")
    p.add_argument("--model", default=TFLITE_PATH,
                   help="path to int8 TFLite model")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
