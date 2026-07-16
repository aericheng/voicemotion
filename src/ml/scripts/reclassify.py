"""Re-apply classifier to existing manifest without re-running Whisper.

Reads the manifest from a previous auto_label run, recomputes labels using
the current classify() (fuzzy matching included), renames any files whose
label changed, and rewrites the manifest in place.

Usage:
  python -m src.ml.scripts.reclassify --output src/ml/data/labeled
"""

import argparse
import csv
import shutil
from pathlib import Path

from src.ml.scripts.auto_label import classify


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True, type=Path,
                   help="Same dir passed as --output to auto_label (contains _manifest.csv)")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def main():
    args = parse_args()
    manifest = args.output / "_manifest.csv"
    if not manifest.exists():
        raise SystemExit(f"manifest not found: {manifest}")

    rows = list(csv.reader(manifest.open(encoding="utf-8")))
    header, body = rows[0], rows[1:]

    changes = []  # (idx, old_label, new_label, old_dst, new_dst)
    new_body = []
    for i, row in enumerate(body):
        src, dst, old_label, rms, transcript = row
        if old_label in ("ERROR", "silence") or not transcript:
            new_body.append(row)
            continue
        new_label = classify(transcript)
        if new_label == old_label:
            new_body.append(row)
            continue
        old_dst_path = Path(dst)
        new_name = old_dst_path.name.replace(f"{old_label}_", f"{new_label}_", 1)
        new_dst_path = old_dst_path.with_name(new_name)
        changes.append((i, old_label, new_label, old_dst_path, new_dst_path))
        new_body.append([src, str(new_dst_path), new_label, rms, transcript])

    print(f"Total rows: {len(body)}")
    print(f"Label changes: {len(changes)}")

    from collections import Counter
    promo = Counter((c[1], c[2]) for c in changes)
    for (old, new), n in sorted(promo.items(), key=lambda x: -x[1]):
        print(f"  {n:>4}  {old} -> {new}")

    if args.dry_run:
        print("\n(dry-run, no files moved)")
        return

    moved = missing = 0
    for _, _, _, old_rel, new_rel in changes:
        old_full = args.output / old_rel
        new_full = args.output / new_rel
        if not old_full.exists():
            missing += 1
            continue
        new_full.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_full), str(new_full))
        moved += 1
    print(f"\nMoved {moved} files; missing {missing}")

    with manifest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(new_body)
    print(f"Manifest updated: {manifest}")

    final_counts = Counter(r[2] for r in new_body)
    print("\n=== New label distribution ===")
    for label in sorted(final_counts):
        print(f"  {label:<8} {final_counts[label]}")


if __name__ == "__main__":
    main()
