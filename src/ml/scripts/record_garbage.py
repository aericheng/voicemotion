"""Record non-keyword noise (cough, clap, ambient, chatter, ...) and slice it
into 1-second chunks for the silence class.

Usage:
    python scripts/record_garbage.py                 # 60 s, default mic
    python scripts/record_garbage.py --duration 90   # 90 s
    python scripts/record_garbage.py --device 1      # specific mic

Workflow:
    1. Run this; it counts down 3-2-1, then records continuously for --duration.
    2. While recording, make varied non-keyword noises:
         cough, clap, throat clear, finger snap, keyboard tap, chair creak,
         hum, sigh, "hello / good morning / 你好" (any non-keyword speech).
    3. Script slices the recording into 1-second chunks, drops near-silent
       ones (peak < --vad-peak), and saves the rest to data/raw/silence/.
    4. Retrain: `python -m voicemotion_kws.train --rebuild-cache`
"""
from __future__ import annotations

import argparse
import os
import sys
import time

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import sounddevice as sd
import soundfile as sf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import SAMPLE_RATE, N_SAMPLES, DATA_RAW_DIR


def _resolve_default_device() -> int:
    default = sd.default.device
    try:
        return int(default[0])
    except (TypeError, IndexError):
        return int(default)


def main(args: argparse.Namespace) -> None:
    dev_idx = args.device if args.device is not None else _resolve_default_device()
    dev_info = sd.query_devices(dev_idx)
    print(f"Using mic [{dev_idx}] {dev_info['name']}")
    print(f"Recording {args.duration} s at {SAMPLE_RATE} Hz mono")
    print()
    print("Make varied non-keyword noise: cough, clap, throat clear, snap,")
    print("keyboard tap, ambient room noise, non-keyword speech (中文閒聊).")
    print("Do NOT say grasp/release/point/stop/demo.")
    print()

    for n in (3, 2, 1):
        sys.stdout.write(f"\r  recording in {n}... ")
        sys.stdout.flush()
        time.sleep(0.7)
    sys.stdout.write("\r  >>> RECORDING <<<      \n")
    sys.stdout.flush()

    audio = sd.rec(
        int(args.duration * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        device=dev_idx,
    )
    sd.wait()
    y = audio.flatten()
    print(f"  Captured {len(y)/SAMPLE_RATE:.1f} s, peak={np.abs(y).max():.3f}")

    # Slice into 1-sec windows with --hop step
    out_dir = os.path.join(args.dst, "silence")
    os.makedirs(out_dir, exist_ok=True)
    hop = int(args.hop * SAMPLE_RATE)
    n_chunks = max(0, (len(y) - N_SAMPLES) // hop + 1)
    saved = dropped = 0
    next_idx = _next_index(out_dir, prefix="garbage_")
    for i in range(n_chunks):
        start = i * hop
        chunk = y[start : start + N_SAMPLES]
        peak = float(np.abs(chunk).max())
        if peak < args.vad_peak:
            dropped += 1
            continue
        path = os.path.join(out_dir, f"garbage_{next_idx + saved:04d}.wav")
        sf.write(path, chunk, SAMPLE_RATE, subtype="PCM_16")
        saved += 1

    print()
    print(f"  Saved   : {saved} chunks to {out_dir}/garbage_NNNN.wav")
    print(f"  Dropped : {dropped} chunks below VAD peak {args.vad_peak}")
    print()
    print("Next:")
    print("  python -m voicemotion_kws.train --rebuild-cache")


def _next_index(out_dir: str, prefix: str) -> int:
    existing = [
        f for f in os.listdir(out_dir)
        if f.startswith(prefix) and f.endswith(".wav")
    ]
    nums = []
    for f in existing:
        stem = f[len(prefix):-4]
        try:
            nums.append(int(stem))
        except ValueError:
            pass
    return (max(nums) + 1) if nums else 0


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--duration", type=float, default=60.0,
                   help="seconds to record (default 60)")
    p.add_argument("--hop",      type=float, default=0.5,
                   help="hop between 1-sec windows in seconds (default 0.5 = 50%% overlap)")
    p.add_argument("--device",   type=int,   default=None,
                   help="mic device index")
    p.add_argument("--vad-peak", type=float, default=0.05,
                   help="drop chunks with peak below this (default 0.05)")
    p.add_argument("--dst",      default=DATA_RAW_DIR,
                   help="raw data dir (default data/raw/)")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
