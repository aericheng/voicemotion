"""Auto-label raw recordings with Whisper + RMS gate.

Local port of `src/ml/notebooks/Recognition_Rename_audio_files.ipynb`.

Reads recursively from --input, transcribes each audio file with Whisper,
and copies it to --output with a `{label}_` prefix:
  - `silence`   if RMS < silence_thresh
  - `<word>`    if any TARGET_WORDS appears in the transcription
  - `unknown`   otherwise

Usage:
  python -m src.ml.scripts.auto_label \
    --input  src/ml/data/raw_labeled \
    --output src/ml/data/labeled \
    --model  turbo
"""

import argparse
import csv
import shutil
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

TARGET_WORDS = ("grasp", "release", "point", "stop", "demo")
SUPPORTED_EXT = (".wav", ".m4a", ".mp3", ".flac", ".ogg")
STRIP_CHARS = str.maketrans("", "", ".,!?- ")
FUZZY_THRESHOLD = 1
FUZZY_MIN_LEN = 3
FUZZY_MAX_LEN = 10


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--model", default="turbo",
                   help="Whisper model size: tiny/base/small/medium/large/turbo")
    p.add_argument("--silence-thresh", type=float, default=0.005)
    p.add_argument("--language", default="en")
    p.add_argument("--flat", action="store_true",
                   help="Flatten output (no per-speaker subdirs)")
    return p.parse_args()


def _lev(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def classify(text: str) -> str:
    text = text.lower().translate(STRIP_CHARS)
    if not text:
        return "unknown"
    for w in TARGET_WORDS:
        if w in text:
            return w
    if FUZZY_MIN_LEN <= len(text) <= FUZZY_MAX_LEN:
        best_w, best_d = None, FUZZY_THRESHOLD + 1
        for w in TARGET_WORDS:
            d = _lev(text, w)
            if d < best_d:
                best_w, best_d = w, d
        if best_w is not None:
            return best_w
    return "unknown"


def main():
    args = parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    files = [p for p in args.input.rglob("*") if p.suffix.lower() in SUPPORTED_EXT]
    if not files:
        sys.exit(f"No audio under {args.input}")

    print(f"Found {len(files)} files. Loading Whisper '{args.model}'...")
    import whisper
    import librosa
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model = whisper.load_model(args.model, device=device)
    except Exception as e:
        print(f"GPU load failed ({e}); falling back to CPU")
        device = "cpu"
        model = whisper.load_model(args.model, device="cpu")
    print(f"Model loaded on {device}. fp16={device == 'cuda'}")

    manifest_path = args.output / "_manifest.csv"
    counts: dict[str, int] = {}
    with manifest_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["src", "dst", "label", "rms", "transcript"])

        for i, src in enumerate(files, 1):
            rel = src.relative_to(args.input)
            try:
                y, sr = librosa.load(str(src), sr=None)
                rms = float(librosa.feature.rms(y=y).mean())

                if rms < args.silence_thresh:
                    label = "silence"
                    text = ""
                else:
                    result = model.transcribe(str(src), language=args.language,
                                              fp16=(device == "cuda"))
                    text = result["text"].strip()
                    label = classify(text)

                if args.flat:
                    dst = args.output / f"{label}_{src.name}"
                else:
                    parent = rel.parent if rel.parent != Path(".") else Path("")
                    dst_dir = args.output / parent
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    dst = dst_dir / f"{label}_{src.name}"

                shutil.copy2(src, dst)
                counts[label] = counts.get(label, 0) + 1
                writer.writerow([str(rel), str(dst.relative_to(args.output)),
                                 label, f"{rms:.5f}", text])

                marker = "[?]" if label == "unknown" else "[OK]"
                print(f"{i:>4}/{len(files)} {marker} {label:<8} {rel}"
                      + (f"   <- '{text}'" if label == "unknown" else ""))

            except Exception as e:
                print(f"{i:>4}/{len(files)} [ERR] {rel}: {e}")
                writer.writerow([str(rel), "", "ERROR", "", str(e)])

    print("\n=== Summary ===")
    for label in sorted(counts):
        print(f"  {label:<8} {counts[label]}")
    print(f"\nManifest: {manifest_path}")


if __name__ == "__main__":
    main()
