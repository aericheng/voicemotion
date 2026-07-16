#!/usr/bin/env python3
"""Whisper-verify venue-silence chunks for keyword contamination.

Strategy (correct, avoids 1-sec hallucination):
  1. Read manifest from data/raw/silence/_silence_venue_manifest.csv
     (produced by slice_venue_silence.py — has chunk start/end times in source m4a)
  2. For each unique source m4a, transcribe the FULL clip with Whisper large-v3
     using word_timestamps=True. Full-clip context avoids the per-chunk
     hallucination problem ("thank you", "subscribe", etc.) that plagues
     1-sec inputs.
  3. For each transcribed word, check if it matches one of our 5 keywords
     (exact or fuzzy stem match: stop/stopped/stopping all flag).
  4. Find every chunk whose [start_sec, end_sec] in source overlaps the
     keyword's [word_start, word_end] (with 0.5 s padding both sides).
  5. Write a flagged-chunks CSV. The user reviews it before deletion.

Output:
  - data/raw/silence/_silence_venue_flagged.csv  (chunks recommended for deletion)
  - data/raw/silence/_silence_venue_transcripts.csv  (per-source full transcript,
    so user can sanity-check what Whisper actually heard)

Usage:
  python scripts/whisper_verify_silence.py --src ../../Silence
  python scripts/whisper_verify_silence.py --src ../../Silence --model large-v3
  python scripts/whisper_verify_silence.py --apply   (after review: delete flagged wavs)
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import defaultdict
from pathlib import Path


TARGET_WORDS = ("grasp", "release", "point", "stop", "demo")
# Stem → which keyword it represents.  Avoids over-matching common English.
STEM_MAP = {
    "grasp": "grasp", "grasps": "grasp", "grasping": "grasp", "grasped": "grasp",
    "release": "release", "releases": "release", "releasing": "release", "released": "release",
    "point": "point", "points": "point", "pointing": "point", "pointed": "point",
    "stop": "stop", "stops": "stop", "stopping": "stop", "stopped": "stop",
    "demo": "demo", "demos": "demo", "demoing": "demo", "demoed": "demo",
}
WORD_RE = re.compile(r"[a-z]+")


def normalize_word(w: str) -> str:
    """Lowercase + strip punctuation; return only [a-z]+ portion."""
    m = WORD_RE.search(w.lower())
    return m.group() if m else ""


def match_keyword(word: str) -> str | None:
    """Return matched keyword name if word is one of our 5 keywords (or stem)."""
    n = normalize_word(word)
    if not n:
        return None
    return STEM_MAP.get(n)


def transcribe_one(model, src_path: str, language: str = "en") -> tuple[str, list[dict]]:
    """Transcribe a full source audio file with word-level timestamps."""
    import torch
    fp16 = bool(torch.cuda.is_available())
    result = model.transcribe(
        src_path,
        language=language,
        fp16=fp16,
        word_timestamps=True,
        condition_on_previous_text=False,  # avoid run-on hallucinations
        no_speech_threshold=0.8,            # higher → more conservative (treat as silence)
    )
    full_text = result.get("text", "").strip()
    words: list[dict] = []
    for seg in result.get("segments", []):
        for w in seg.get("words", []) or []:
            words.append({
                "word": w.get("word", "").strip(),
                "start": float(w.get("start", 0.0)),
                "end":   float(w.get("end", 0.0)),
                "prob":  float(w.get("probability", 1.0)),
            })
    return full_text, words


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="../../Silence",
                    help="Folder with original m4a files")
    ap.add_argument("--manifest",
                    default="data/raw/silence/_silence_venue_manifest.csv",
                    help="Manifest produced by slice_venue_silence.py")
    ap.add_argument("--out-dir", default="data/raw/silence",
                    help="Folder to write _silence_venue_flagged.csv etc.")
    ap.add_argument("--model", default="large-v3",
                    help="Whisper model name")
    ap.add_argument("--language", default="en",
                    help="Whisper language hint (default: en)")
    ap.add_argument("--padding-sec", type=float, default=0.5,
                    help="Extra padding when overlapping keyword ↔ chunk")
    ap.add_argument("--min-prob", type=float, default=0.30,
                    help="Min word probability to flag (filters Whisper "
                         "hallucinations on noise)")
    ap.add_argument("--apply", action="store_true",
                    help="Delete the wav files listed in flagged CSV. "
                         "Run AFTER reviewing the CSV.")
    args = ap.parse_args()

    flagged_csv = Path(args.out_dir) / "_silence_venue_flagged.csv"

    if args.apply:
        # Apply mode: read flagged CSV, delete those wav files.
        if not flagged_csv.exists():
            print(f"[err] No flagged CSV at {flagged_csv}. Run without --apply first.")
            sys.exit(1)
        n_deleted = n_missing = 0
        with flagged_csv.open() as fh:
            for row in csv.DictReader(fh):
                p = row["wav"]
                if os.path.exists(p):
                    os.remove(p)
                    n_deleted += 1
                else:
                    n_missing += 1
        print(f"Deleted {n_deleted} wav files (missing: {n_missing})")
        return

    # ── Verify mode ─────────────────────────────────────────────────────────
    if not Path(args.manifest).exists():
        print(f"[err] Manifest not found: {args.manifest}")
        sys.exit(1)

    # Load manifest
    manifest_rows: list[dict] = []
    with open(args.manifest) as fh:
        for row in csv.DictReader(fh):
            row["start_sec"] = float(row["start_sec"])
            row["end_sec"]   = float(row["end_sec"])
            row["rms"]       = float(row["rms"])
            manifest_rows.append(row)

    by_src: dict[str, list[dict]] = defaultdict(list)
    for r in manifest_rows:
        by_src[r["src_m4a"]].append(r)
    print(f"Loaded {len(manifest_rows)} chunks from "
          f"{len(by_src)} source m4a files")

    # Load Whisper
    print(f"Loading Whisper '{args.model}' …")
    import whisper
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = whisper.load_model(args.model, device=device)
    print(f"  on {device} (fp16={device=='cuda'})")

    # Pre-flight: verify all source m4a files exist
    src_dir = Path(args.src).resolve()
    missing = [n for n in by_src if not (src_dir / n).exists()]
    if missing:
        print(f"[err] {len(missing)} source m4a missing in {src_dir}: "
              f"{missing[:3]}")
        sys.exit(1)

    # Transcribe each source m4a
    flagged: list[dict] = []
    transcripts: list[dict] = []

    for i, src_name in enumerate(sorted(by_src.keys()), 1):
        src_path = str(src_dir / src_name)
        n_chunks = len(by_src[src_name])
        print(f"  [{i:2d}/{len(by_src):2d}] {src_name} "
              f"({n_chunks} chunks) …", end=" ", flush=True)

        try:
            full_text, words = transcribe_one(model, src_path, args.language)
        except Exception as e:
            print(f"FAILED: {e}")
            continue

        # Find keyword occurrences in word list
        kw_hits: list[tuple[float, float, str, str, float]] = []
        for w in words:
            kw = match_keyword(w["word"])
            if kw is None:
                continue
            if w["prob"] < args.min_prob:
                continue   # likely hallucination
            kw_hits.append((w["start"], w["end"], w["word"], kw, w["prob"]))

        transcripts.append({
            "src_m4a":      src_name,
            "n_chunks":     n_chunks,
            "n_keyword_hits": len(kw_hits),
            "transcript":   full_text[:400],   # truncate for CSV
        })

        if not kw_hits:
            print("clean")
            continue

        print(f"⚠ {len(kw_hits)} keyword hit(s)")
        for ks, ke, w_orig, kw, p in kw_hits:
            print(f"        [{ks:6.2f}–{ke:6.2f}s] '{w_orig}' → {kw} (p={p:.2f})")

        # Map keyword time intervals to chunks
        for chunk in by_src[src_name]:
            cstart, cend = chunk["start_sec"], chunk["end_sec"]
            for ks, ke, w_orig, kw, p in kw_hits:
                pad = args.padding_sec
                # Intervals overlap iff (cstart <= ke + pad) AND (ks - pad <= cend)
                if cstart <= ke + pad and ks - pad <= cend:
                    flagged.append({
                        "wav":          chunk["wav"],
                        "src_m4a":      src_name,
                        "chunk_start":  round(cstart, 3),
                        "chunk_end":    round(cend, 3),
                        "rms":          round(chunk["rms"], 4),
                        "kw_start":     round(ks, 3),
                        "kw_end":       round(ke, 3),
                        "whisper_word": w_orig,
                        "matched_kw":   kw,
                        "kw_prob":      round(p, 3),
                    })
                    break   # one keyword overlap is enough to flag the chunk

    # Write outputs
    flagged_csv.parent.mkdir(parents=True, exist_ok=True)
    if flagged:
        with flagged_csv.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(flagged[0].keys()))
            w.writeheader()
            w.writerows(flagged)
    else:
        flagged_csv.write_text("(no contaminated chunks detected)\n")

    transcripts_csv = Path(args.out_dir) / "_silence_venue_transcripts.csv"
    with transcripts_csv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(transcripts[0].keys()) if transcripts else
                            ["src_m4a", "n_chunks", "n_keyword_hits", "transcript"])
        w.writeheader()
        w.writerows(transcripts)

    # Summary
    print(f"\n=== Summary ===")
    print(f"Total chunks: {len(manifest_rows)}")
    print(f"Flagged for deletion: {len(flagged)} "
          f"({100.0 * len(flagged) / max(1, len(manifest_rows)):.1f}%)")
    print(f"Sources with keyword hits: "
          f"{sum(1 for t in transcripts if t['n_keyword_hits'] > 0)} / {len(transcripts)}")
    print(f"\nReports:")
    print(f"  {flagged_csv}")
    print(f"  {transcripts_csv}")
    print(f"\nReview the flagged CSV.  When happy, run with --apply to delete:")
    print(f"  python scripts/whisper_verify_silence.py --apply")


if __name__ == "__main__":
    main()
