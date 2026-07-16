#!/usr/bin/env python3
"""Whisper-transcribe venue_record/*.m4a to discover hidden keyword utterances.

These 257 m4a files were recorded at the demo venue (Songshan / Taipei Dome).
Earlier prediction-distribution analysis suggests they're mostly keyword
utterances — but unlabeled, so we can't use them for training.

This script:
  1. Transcribes each m4a with Whisper large-v3
  2. Maps transcript → keyword class (grasp/release/point/stop/demo) via
     same fuzzy-stem logic as scripts/auto_label.py
  3. Writes a CSV that can be fed into a future re-ingest as venue-acoustic
     keyword training samples.

Output: venue_record/_whisper_labels.csv
  cols: filename, keyword (or 'unknown'), confidence, transcript

Usage:
  python scripts/whisper_label_venue_record.py --src ../../venue_record
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

TARGET_WORDS = ("grasp", "release", "point", "stop", "demo")
STEM_MAP = {
    "grasp": "grasp", "grasps": "grasp", "grasping": "grasp", "grasped": "grasp",
    "release": "release", "releases": "release", "releasing": "release", "released": "release",
    "point": "point", "points": "point", "pointing": "point", "pointed": "point",
    "stop": "stop", "stops": "stop", "stopping": "stop", "stopped": "stop",
    "demo": "demo", "demos": "demo", "demoing": "demo", "demoed": "demo",
}
WORD_RE = re.compile(r"[a-z]+")


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--src", default="../../venue_record")
    p.add_argument("--out", default="../../venue_record/_whisper_labels.csv")
    p.add_argument("--model", default="large-v3")
    p.add_argument("--language", default="en")
    return p.parse_args()


def normalize_word(w: str) -> str:
    m = WORD_RE.search(w.lower())
    return m.group() if m else ""


def classify_transcript(words: list[dict]) -> tuple[str, float, str]:
    """Return (keyword | 'unknown', best_word_prob, matched_word).

    Pick the highest-confidence keyword detection.  If multiple keywords
    appear, use the most-confident one.  If none, return 'unknown'.
    """
    best_kw, best_prob, best_word = "unknown", 0.0, ""
    for w in words:
        n = normalize_word(w.get("word", ""))
        kw = STEM_MAP.get(n)
        if kw is None:
            continue
        p = float(w.get("probability", 0.0))
        if p > best_prob:
            best_kw, best_prob, best_word = kw, p, w.get("word", "")
    return best_kw, best_prob, best_word


def main():
    args = parse_args()
    src = Path(args.src).resolve()
    files = sorted(src.glob("*.m4a"))
    if not files:
        print(f"[err] No m4a in {src}", file=sys.stderr)
        sys.exit(1)
    print(f"Found {len(files)} m4a in {src}")

    # Load Whisper
    print(f"Loading Whisper '{args.model}' …")
    import whisper, torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = whisper.load_model(args.model, device=device)
    print(f"  on {device} (fp16={device=='cuda'})")

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    counts = Counter()
    for i, f in enumerate(files, 1):
        try:
            result = model.transcribe(
                str(f),
                language=args.language,
                fp16=(device == "cuda"),
                word_timestamps=True,
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
            )
        except Exception as e:
            print(f"  [skip] {f.name}: {e}")
            continue

        text = result.get("text", "").strip()
        words = []
        for seg in result.get("segments", []):
            for w in seg.get("words", []) or []:
                words.append({
                    "word": w.get("word", "").strip(),
                    "probability": float(w.get("probability", 1.0)),
                })

        kw, prob, matched = classify_transcript(words)
        counts[kw] += 1
        rows.append({
            "filename":   f.name,
            "keyword":    kw,
            "confidence": round(prob, 3),
            "matched_word": matched,
            "transcript": text[:200],
        })

        marker = f"  → {kw}" if kw != "unknown" else ""
        print(f"  [{i:3d}/{len(files):3d}] {f.name:55s} '{text[:50]}'{marker}")

    # Save CSV
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh, fieldnames=["filename", "keyword", "confidence",
                            "matched_word", "transcript"])
        w.writeheader()
        w.writerows(rows)

    # Summary
    print(f"\n=== Summary ({len(rows)} files) ===")
    for kw in TARGET_WORDS + ("unknown",):
        c = counts.get(kw, 0)
        pct = 100.0 * c / max(1, len(rows))
        print(f"  {kw:10s}: {c:3d} ({pct:5.1f}%)")

    print(f"\nWrote {out_path}")
    print(f"\nNext: review CSV. Files with keyword != 'unknown' AND confidence > 0.5")
    print(f"      can be added to recorder_labeled_v3 for v0.10 venue-aware training.")


if __name__ == "__main__":
    main()
