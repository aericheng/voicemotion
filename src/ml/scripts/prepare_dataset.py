"""Organize uploaded WAV files into data/raw/<label>/ directories.

Run this once after uploading your recordings.

Usage:
    python scripts/prepare_dataset.py --src /path/to/uploaded/wavs
    python scripts/prepare_dataset.py --src /path/to/uploaded/wavs --dry-run

Expected input layouts (auto-detected):
  A) Already organized:
       /path/to/uploaded/wavs/
           grasp/      *.wav
           release/    *.wav
           ...

  B) Flat with label prefix in filename:
       grasp_001.wav, release_003.wav, ...

  C) Interactive: script lists each file and asks for label.
"""
from __future__ import annotations

import argparse
import os
import sys
import shutil
import glob

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import LABELS, DATA_RAW_DIR


def main(args: argparse.Namespace) -> None:
    src = os.path.abspath(args.src)
    dst_root = os.path.abspath(args.dst)

    # Create destination dirs
    for label in LABELS:
        os.makedirs(os.path.join(dst_root, label), exist_ok=True)
    os.makedirs(os.path.join(dst_root, "_background_noise_"), exist_ok=True)

    # Auto-detect layout
    all_wavs = glob.glob(os.path.join(src, "**/*.wav"), recursive=True)
    print(f"Found {len(all_wavs)} WAV files in {src}")

    copied = 0
    skipped = 0

    for wav_path in sorted(all_wavs):
        rel = os.path.relpath(wav_path, src)
        parts = rel.replace("\\", "/").split("/")

        # Layout A: first path component is label
        parent = parts[0].lower()
        label = _match_label(parent)

        if label is None:
            # Layout B: filename prefix.  Require an underscore/hyphen separator
            # so "stoplight_001.wav" doesn't get classified as "stop", and
            # "demoiselle_001.wav" doesn't become "demo".
            fname = os.path.splitext(os.path.basename(wav_path))[0].lower()
            for l in LABELS:
                if fname.startswith(l + "_") or fname.startswith(l + "-"):
                    label = l
                    break

        if label is None:
            if args.verbose:
                print(f"  [skip] can't infer label for: {rel}")
            skipped += 1
            continue

        dst = os.path.join(dst_root, label, os.path.basename(wav_path))
        if os.path.exists(dst):
            skipped += 1
            continue

        if args.dry_run:
            print(f"  [dry] {rel} → {label}/")
        else:
            shutil.copy2(wav_path, dst)
        copied += 1

    action = "Would copy" if args.dry_run else "Copied"
    print(f"\n{action} {copied} files, skipped {skipped}.")

    # Print summary
    print("\nDataset summary:")
    for label in LABELS:
        n = len(glob.glob(os.path.join(dst_root, label, "*.wav")))
        min_n = 500 if label == "silence" else 600
        status = "✓" if n >= min_n else f"⚠  need ≥{min_n}"
        print(f"  {label:10s}: {n:5d}  {status}")


def _match_label(s: str) -> str | None:
    for label in LABELS:
        if s == label or s == label + "s":
            return label
    return None


def _parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--src",     required=True, help="Source directory with uploaded WAVs")
    p.add_argument("--dst",     default=DATA_RAW_DIR)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
