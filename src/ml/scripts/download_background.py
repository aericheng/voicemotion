"""Download background noise files for augmentation.

Downloads the _background_noise_ split from Google Speech Commands v2.
These ~68 long-form noise WAVs cover: white noise, pink noise, running tap,
doing dishes, dude miaowing, exercise bike, etc.

Usage:
    python scripts/download_background.py
    python scripts/download_background.py --out data/raw/_background_noise_
"""
from __future__ import annotations

import argparse
import os
import tarfile
import tempfile
import urllib.request
import hashlib
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import BACKGROUND_NOISE_DIR

SPEECH_COMMANDS_URL = (
    "https://storage.googleapis.com/download.tensorflow.org/"
    "data/speech_commands_v0.02.tar.gz"
)
# MD5 of the full archive (as of 2024) — set to None to skip check
ARCHIVE_MD5: str | None = None
ARCHIVE_NAME = "speech_commands_v0.02.tar.gz"


def main(args: argparse.Namespace) -> None:
    os.makedirs(args.out, exist_ok=True)

    existing = [f for f in os.listdir(args.out) if f.endswith(".wav")]
    if existing:
        print(f"Found {len(existing)} WAV(s) already in {args.out} — skipping download.")
        return

    archive = os.path.join(args.cache_dir, ARCHIVE_NAME)
    os.makedirs(args.cache_dir, exist_ok=True)

    if not os.path.exists(archive):
        print(f"Downloading Speech Commands v2 (~2.3 GB) …")
        print(f"  URL: {SPEECH_COMMANDS_URL}")
        print("  This takes a few minutes on a typical connection.")
        _download_with_progress(SPEECH_COMMANDS_URL, archive)
    else:
        print(f"Using cached archive: {archive}")

    print("Extracting _background_noise_/ …")
    with tarfile.open(archive, "r:gz") as tar:
        members = [m for m in tar.getmembers()
                   if m.name.startswith("_background_noise_/") and m.name.endswith(".wav")]
        for member in members:
            fname = os.path.basename(member.name)
            target = os.path.join(args.out, fname)
            if not os.path.exists(target):
                member.name = fname
                tar.extract(member, path=args.out)
                print(f"  Extracted: {fname}")

    n = len([f for f in os.listdir(args.out) if f.endswith(".wav")])
    print(f"\nDone. {n} noise WAV files in {args.out}")
    print("These will be used for SNR -5 ~ +10 dB augmentation (SDD §9.1).")


def _download_with_progress(url: str, dest: str) -> None:
    def _hook(count, block_size, total_size):
        pct = min(int(count * block_size * 100 / total_size), 100) if total_size > 0 else 0
        print(f"\r  {pct}% …", end="", flush=True)
    urllib.request.urlretrieve(url, dest, reporthook=_hook)
    print()


def _parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--out",       default=BACKGROUND_NOISE_DIR)
    p.add_argument("--cache-dir",
                   default=os.path.join(tempfile.gettempdir(), "speech_commands_cache"),
                   help="where to save the 2.3 GB archive (default: system temp dir)")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
