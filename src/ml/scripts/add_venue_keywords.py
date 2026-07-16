#!/usr/bin/env python3
"""Take Whisper-labeled venue keywords from venue_record/_whisper_labels.csv
and split them 80/20 into:
  - recorder_labeled_v2/<keyword>_venue_<idx>.m4a  (training)
  - venue_record_eval/<keyword>_venue_<idx>.m4a    (held-out eval)

Files Whisper labeled 'unknown' are skipped (we can't trust they're keyword).

This is the LEVERAGE step: the model has never seen venue-acoustic keyword
utterances — adding 158 venue keyword originals (×100 augmented = 15800 more
training samples in venue acoustic) directly addresses the v0.9 over-rejection
problem.

Usage:
  python scripts/add_venue_keywords.py
  python scripts/add_venue_keywords.py --eval-frac 0.2 --seed 42 --dry-run
"""
from __future__ import annotations

import argparse
import csv
import random
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv",
                    default="../../venue_record/_whisper_labels.csv",
                    help="Whisper labels CSV from whisper_label_venue_record.py")
    ap.add_argument("--src-dir",
                    default="../../venue_record",
                    help="Folder where the m4a files actually live")
    ap.add_argument("--train-dir",
                    default="../../recorder_labeled_v2",
                    help="Where to write training-bound venue keywords")
    ap.add_argument("--eval-dir",
                    default="../../venue_record_eval",
                    help="Where to write held-out venue eval keywords")
    ap.add_argument("--eval-frac", type=float, default=0.20,
                    help="Fraction of venue keywords held out for eval (default 0.2)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--min-conf", type=float, default=0.0,
                    help="Skip Whisper detections below this confidence "
                         "(default 0 = use all 198 keyword detections)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    csv_path = Path(args.csv).resolve()
    src_dir  = Path(args.src_dir).resolve()
    train_dir = Path(args.train_dir).resolve()
    eval_dir  = Path(args.eval_dir).resolve()

    if not csv_path.exists():
        sys.exit(f"[err] CSV not found: {csv_path}")
    if not src_dir.is_dir():
        sys.exit(f"[err] Source dir not found: {src_dir}")

    rows = list(csv.DictReader(csv_path.open()))
    keyword_rows = [r for r in rows
                    if r["keyword"] != "unknown"
                    and float(r["confidence"]) >= args.min_conf]
    print(f"Loaded {len(rows)} rows; {len(keyword_rows)} are keyword detections "
          f"with conf ≥ {args.min_conf}")

    # Group by keyword
    by_kw: dict[str, list[dict]] = defaultdict(list)
    for r in keyword_rows:
        by_kw[r["keyword"]].append(r)

    # Per-keyword 80/20 stratified split
    rng = random.Random(args.seed)
    train_rows: list[dict] = []
    eval_rows:  list[dict] = []
    for kw, items in by_kw.items():
        rng.shuffle(items)
        n_eval = max(1, int(round(len(items) * args.eval_frac)))
        eval_rows.extend(items[:n_eval])
        train_rows.extend(items[n_eval:])

    print(f"\nStratified 80/20 split:")
    print(f"  train (going to {train_dir.name}/): {len(train_rows)}")
    print(f"  eval  (going to {eval_dir.name}/):  {len(eval_rows)}")
    train_kw = Counter(r["keyword"] for r in train_rows)
    eval_kw  = Counter(r["keyword"] for r in eval_rows)
    for kw in ("grasp", "release", "point", "stop", "demo"):
        print(f"    {kw:8s} train={train_kw.get(kw,0):3d}  "
              f"eval={eval_kw.get(kw,0):3d}")

    if args.dry_run:
        print("\n(dry-run — no files copied)")
        return

    # Make sure dirs exist
    train_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    # Per-keyword counter for naming uniqueness
    kw_idx: dict[str, int] = defaultdict(int)

    def _copy(src_name: str, kw: str, dst_root: Path) -> str:
        kw_idx[kw] += 1
        new_name = f"{kw}_venue_{kw_idx[kw]:03d}.m4a"
        src = src_dir / src_name
        dst = dst_root / new_name
        if not src.exists():
            print(f"  [skip] missing src {src}")
            return ""
        shutil.copy2(src, dst)
        return new_name

    print(f"\nCopying {len(train_rows)} files → {train_dir}")
    for r in train_rows:
        _copy(r["filename"], r["keyword"], train_dir)

    # Reset counters so eval files start at 001 again (separate namespace)
    kw_idx.clear()
    print(f"Copying {len(eval_rows)} files → {eval_dir}")
    for r in eval_rows:
        _copy(r["filename"], r["keyword"], eval_dir)

    # Final verification
    print(f"\n=== Final counts ===")
    n_train = len(list(train_dir.glob("*_venue_*.m4a")))
    n_eval  = len(list(eval_dir.glob("*_venue_*.m4a")))
    print(f"  {train_dir}/*_venue_*.m4a  : {n_train}")
    print(f"  {eval_dir}/*_venue_*.m4a   : {n_eval}")
    print(f"\nNext: re-ingest + train v0.10")


if __name__ == "__main__":
    main()
