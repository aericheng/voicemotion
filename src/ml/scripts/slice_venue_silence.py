#!/usr/bin/env python3
"""Slice venue ambient-silence m4a recordings into 1-sec wav chunks.

Output goes into data/raw/silence/silence_venue_*.wav, where dataset.collect_files
will pick them up as silence-class samples (via the existing 'silence' folder mapping).

Each chunk is 16 kHz mono float32, 16000 samples (1 sec exactly), saved as
PCM-16 wav (matches what the rest of the training pipeline writes).

Usage:
    python scripts/slice_venue_silence.py --src ../../Silence --dst data/raw/silence
    python scripts/slice_venue_silence.py --src ../../Silence --dry-run
"""
from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

# Ensure src/ml/ on path so we can import voicemotion_kws.config
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from voicemotion_kws.config import SAMPLE_RATE, N_SAMPLES  # noqa: E402

WINDOW_SAMPLES = N_SAMPLES                # 16000  (1.0 s)
HOP_SAMPLES    = N_SAMPLES // 2           # 8000   (0.5 s)
SKIP_HEAD      = N_SAMPLES // 4           # 4000   (0.25 s)
SKIP_TAIL      = N_SAMPLES // 4           # 4000   (0.25 s)


def m4a_to_pcm(m4a_path: str) -> np.ndarray:
    """Convert any m4a (any SR / channels) to 16 kHz mono float32."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-i", m4a_path,
             "-ac", "1",
             "-ar", str(SAMPLE_RATE),
             "-acodec", "pcm_f32le",
             tmp_path],
            check=True,
        )
        y, sr = sf.read(tmp_path, dtype="float32")
        assert sr == SAMPLE_RATE, f"unexpected SR {sr} from ffmpeg"
        return y
    finally:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass


def slice_clip(y: np.ndarray) -> list[tuple[np.ndarray, int]]:
    """Slice 1D float32 audio into 1-sec windows with 0.5 s hop.

    Returns a list of (chunk, start_sample_in_source).  The start sample
    is in source-coordinates so we can later map a Whisper-detected
    keyword timestamp back to the affected chunk.

    Skips the first 0.25 s and last 0.25 s if the clip is long enough,
    to avoid recording-start/stop transients.  For very short clips
    (< 1.5 s) we just take whatever fits.
    """
    n = len(y)
    if n < WINDOW_SAMPLES:
        return []  # can't make even one chunk
    if n >= WINDOW_SAMPLES + SKIP_HEAD + SKIP_TAIL:
        start, end = SKIP_HEAD, n - SKIP_TAIL
    else:
        start, end = 0, n
    out = []
    for i in range(start, end - WINDOW_SAMPLES + 1, HOP_SAMPLES):
        out.append((np.ascontiguousarray(y[i:i + WINDOW_SAMPLES]), i))
    return out


def save_wav(y: np.ndarray, path: str) -> None:
    """Write float32 array as 16-bit PCM wav at 16 kHz mono."""
    y = np.clip(y, -1.0, 1.0)
    pcm = (y * 32767.0).astype(np.int16)
    sf.write(path, pcm, SAMPLE_RATE, subtype="PCM_16")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="Folder containing venue *.m4a")
    ap.add_argument("--dst", default="data/raw/silence",
                    help="Output folder (default: data/raw/silence)")
    ap.add_argument("--prefix", default="silence_venue",
                    help="Output filename prefix")
    ap.add_argument("--dry-run", action="store_true",
                    help="Compute slices and stats without writing files")
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.src, "*.m4a")))
    if not files:
        print(f"[err] No m4a in {args.src}", file=sys.stderr)
        sys.exit(1)

    if not args.dry_run:
        os.makedirs(args.dst, exist_ok=True)

    total_chunks = 0
    manifest: list[dict] = []   # rows for the manifest CSV

    for src_idx, f in enumerate(files):
        try:
            y = m4a_to_pcm(f)
        except subprocess.CalledProcessError as e:
            print(f"  [skip] ffmpeg failed on {f}: {e}", file=sys.stderr)
            continue

        chunks = slice_clip(y)
        base = os.path.basename(f)
        n_chunks = len(chunks)

        for ci, (ch, start_sample) in enumerate(chunks):
            rms = float(np.sqrt(np.mean(ch ** 2)))
            fname = f"{args.prefix}_{src_idx:03d}_{ci:03d}.wav"
            dst_path = os.path.join(args.dst, fname)
            if not args.dry_run:
                save_wav(ch, dst_path)
            manifest.append({
                "wav": dst_path,
                "src_m4a": base,
                "chunk_idx": ci,
                "start_sec": round(start_sample / SAMPLE_RATE, 3),
                "end_sec":   round((start_sample + WINDOW_SAMPLES) / SAMPLE_RATE, 3),
                "rms": round(rms, 5),
            })
            total_chunks += 1

        print(f"  [{src_idx+1:2d}/{len(files):2d}] {base:35s} "
              f"{len(y)/SAMPLE_RATE:6.2f}s → {n_chunks:3d} chunks")

    # Write manifest CSV next to dst (for downstream Whisper-verify step)
    if not args.dry_run and manifest:
        import csv
        manifest_path = os.path.join(args.dst, f"_{args.prefix}_manifest.csv")
        with open(manifest_path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(manifest[0].keys()))
            w.writeheader()
            for row in manifest:
                w.writerow(row)
        print(f"\nWrote manifest → {manifest_path}")

    # ── summary ─────────────────────────────────────────────────────────────
    print()
    print(f"Wrote {total_chunks} venue silence chunks → {args.dst}/  "
          f"({'DRY-RUN' if args.dry_run else 'real'})")

    if manifest:
        rms_values = np.array([m["rms"] for m in manifest])
        print(f"\nRMS distribution across {len(rms_values)} chunks:")
        print(f"  min  : {rms_values.min():.4f}")
        print(f"  median: {np.median(rms_values):.4f}")
        print(f"  mean : {rms_values.mean():.4f}")
        print(f"  95%ile: {np.percentile(rms_values, 95):.4f}")
        print(f"  max  : {rms_values.max():.4f}")
        print(f"\nNOTE: NOT filtering by RMS. Loud chunks are kept because PA + "
              f"chatter at venue are valuable silence-class hard negatives.")
        print(f"      Run scripts/whisper_check_venue_silence.py next to flag "
              f"any chunk that contains the actual keyword words.")


if __name__ == "__main__":
    main()
