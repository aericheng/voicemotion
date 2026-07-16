"""Dataset statistics: count, duration histogram, SNR estimate.

Usage:
    python scripts/analyze_dataset.py
    python scripts/analyze_dataset.py --data-dir data/raw
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import LABELS, DATA_RAW_DIR, SAMPLE_RATE


def main(args: argparse.Namespace) -> None:
    print(f"Analyzing dataset at: {args.data_dir}\n")
    total = 0

    for label in LABELS + ["_unknown_", "_background_noise_"]:
        d = os.path.join(args.data_dir, label)
        if not os.path.isdir(d):
            continue
        wavs = glob.glob(os.path.join(d, "**/*.wav"), recursive=True)
        if not wavs:
            print(f"  {label:20s}: 0 files")
            continue

        durations = []
        rms_values = []
        bad = 0

        for w in wavs:
            try:
                info = sf.info(w)
                dur = info.duration
                durations.append(dur)
                if args.rms:
                    y, _ = sf.read(w, dtype="float32", always_2d=False)
                    rms_values.append(float(np.sqrt(np.mean(y**2))))
            except Exception:
                bad += 1

        n = len(durations)
        total += n
        dur_mean = np.mean(durations)
        dur_std  = np.std(durations)
        rms_str = f"  RMS mean={np.mean(rms_values):.3f}" if rms_values else ""

        min_n = 500 if label == "silence" else 600
        status = "OK" if n >= min_n or label.startswith("_") else f"WARN need >={min_n}"

        print(f"  {label:20s}: {n:5d} files  "
              f"dur={dur_mean:.2f}+-{dur_std:.2f}s  "
              f"{status}{rms_str}"
              + (f"  ({bad} bad)" if bad else ""))

    print(f"\nTotal labeled samples: {total}")

    # Non-1s files warning
    print("\nChecking for non-1s files ...")
    n_bad = 0
    for label in LABELS:
        for w in glob.glob(os.path.join(args.data_dir, label, "**/*.wav"), recursive=True):
            try:
                info = sf.info(w)
                if abs(info.duration - 1.0) > 0.05:
                    if n_bad < 10:
                        print(f"  WARN {w}: {info.duration:.2f}s (expected 1.0s)")
                    n_bad += 1
            except Exception:
                pass
    if n_bad == 0:
        print("  All files are ~1 second OK")
    else:
        print(f"  {n_bad} files deviate from 1.0s -- will be padded/cropped automatically")


def _parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default=DATA_RAW_DIR)
    p.add_argument("--rms",      action="store_true", help="also compute RMS per file (slow)")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
