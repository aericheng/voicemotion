"""One-shot ingestion script for recorder_labeled/*.m4a

Does everything in one command:
  1. Converts *.m4a (and *.wav) to 16 kHz mono WAV via ffmpeg
  2. Parses label from filename prefix  (e.g.  grasp_Recording_001.m4a  -> grasp)
  3. Places converted WAVs in  data/raw/<label>/
  4. Generates offline augmented copies  (default 30x per sample)
     so the small dataset reaches a trainable size
  5. Synthesises a silence class from the unknown recording and white noise

Usage (from src/ml/ directory):
    python scripts/ingest_m4a.py --src ../../recorder_labeled
    python scripts/ingest_m4a.py --src ../../recorder_labeled --augment 50
    python scripts/ingest_m4a.py --src ../../recorder_labeled --dry-run
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys

# Force UTF-8 stdout/stderr so the special glyphs print on Windows cp950.
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np

# -- resolve package path -----------------------------------------------------
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))

from voicemotion_kws.config import (
    LABELS, DATA_RAW_DIR, SAMPLE_RATE, N_SAMPLES,
    TIME_SHIFT_MAX_SAMPLES,
    VOLUME_GAIN_MIN_DB, VOLUME_GAIN_MAX_DB,
    MIN_SILENCE_SAMPLES,
)

# -- constants ----------------------------------------------------------------
SUPPORTED_SRC = (".m4a", ".mp3", ".ogg", ".flac", ".wav", ".aac", ".mp4")
_RNG = np.random.default_rng(42)


def main(args: argparse.Namespace) -> None:
    _check_ffmpeg()

    src_dir = os.path.abspath(args.src)
    dst_root = os.path.abspath(args.dst)

    if not os.path.isdir(src_dir):
        print(f"Error: source directory not found: {src_dir}")
        sys.exit(1)

    # Collect all audio files with a recognisable label prefix
    all_files = _collect_labeled_files(src_dir)
    if not all_files:
        print(f"No labeled audio files found in {src_dir}")
        print("Expected filename format:  <label>_<anything>.m4a")
        print(f"Supported labels: {LABELS}")
        sys.exit(1)

    # Count per label
    from collections import defaultdict
    by_label: dict[str, list[str]] = defaultdict(list)
    for path, label in all_files:
        by_label[label].append(path)

    print(f"\nFound {len(all_files)} audio files:")
    for label in LABELS + ["unknown"]:
        n = len(by_label.get(label, []))
        if n:
            print(f"  {label:10s}: {n} original files")

    if args.dry_run:
        print("\n[dry-run] Would convert and organise files. Exiting.")
        return

    # Create output directories
    for label in LABELS:
        os.makedirs(os.path.join(dst_root, label), exist_ok=True)
    os.makedirs(os.path.join(dst_root, "_unknown_"), exist_ok=True)
    os.makedirs(os.path.join(dst_root, "_background_noise_"), exist_ok=True)

    # Step 1: Convert + copy originals
    print(f"\n[1/3] Converting to 16 kHz mono WAV ...")
    # Track (basename, audio) per label so augmented copies carry their
    # parent's identity and downstream group-aware splits don't leak.
    converted: dict[str, list[tuple[str, np.ndarray]]] = defaultdict(list)

    # dataset.collect_files() reads `_unknown_/`, so map the parsed "unknown"
    # label onto that directory name (the prefix in the filename remains
    # `unknown_...` for human readability).
    def _label_dir(lbl: str) -> str:
        return "_unknown_" if lbl == "unknown" else lbl

    for src_path, label in all_files:
        dst_dir = os.path.join(dst_root, _label_dir(label))
        base = _safe_name(os.path.splitext(os.path.basename(src_path))[0])
        dst_wav = os.path.join(dst_dir, f"{base}.wav")

        if os.path.exists(dst_wav) and not args.force:
            print(f"  [skip] {os.path.basename(dst_wav)} exists")
        else:
            _ffmpeg_to_wav(src_path, dst_wav)
            print(f"  {label}/{base}.wav")

        # Load for augmentation
        y = _load_wav_np(dst_wav)
        if y is not None:
            converted[label].append((base, y))

    # Step 2: Generate silence class -- independent of args.augment so we always
    # reach MIN_SILENCE_SAMPLES (config.py); otherwise small --augment values
    # silently starve the silence class.
    print(f"\n[2/3] Generating silence class ...")
    silence_dir = os.path.join(dst_root, "silence")
    os.makedirs(silence_dir, exist_ok=True)
    n_silence = max(MIN_SILENCE_SAMPLES, args.augment)
    _generate_silence(silence_dir, converted, n_target=n_silence, force=args.force)

    # Step 3: Offline augmentation
    print(f"\n[3/3] Generating {args.augment}x augmented copies per original ...")
    for label in LABELS:
        if label == "silence":
            continue  # already generated above
        originals = converted.get(label, [])
        if not originals:
            print(f"  [warn] No originals for '{label}' -- skipping")
            continue
        dst_dir = os.path.join(dst_root, label)
        _augment_offline(label, originals, dst_dir, n_aug=args.augment, force=args.force)

    # Final summary
    print("\n-- Dataset summary --------------------------------------------")
    total = 0
    for label in LABELS:
        d = os.path.join(dst_root, label)
        n = len(glob.glob(os.path.join(d, "*.wav")))
        total += n
        min_n = 500 if label == "silence" else 600
        status = "OK" if n >= min_n else f"WARN need >={min_n} (have {n})"
        print(f"  {label:10s}: {n:5d}  {status}")
    print(f"  Total: {total}")
    print(f"\n  Run training:  cd src/ml && python -m voicemotion_kws.train")


# --- helpers -----------------------------------------------------------------

def _check_ffmpeg() -> None:
    if shutil.which("ffmpeg") is not None:
        return
    print("Error: ffmpeg not found on PATH.")
    if sys.platform == "win32":
        print("  Windows:  winget install Gyan.FFmpeg   (then reopen the shell)")
        print("  or:       conda install -c conda-forge ffmpeg")
    elif sys.platform == "darwin":
        print("  macOS:    brew install ffmpeg")
    else:
        print("  Linux:    sudo apt-get install -y ffmpeg")
    sys.exit(1)


def _collect_labeled_files(src_dir: str) -> list[tuple[str, str]]:
    """Return [(path, label)] for all audio files with a valid prefix label."""
    result = []
    for fname in sorted(os.listdir(src_dir)):
        ext = os.path.splitext(fname)[1].lower()
        if ext not in SUPPORTED_SRC:
            continue
        base = os.path.splitext(fname)[0]
        label = None
        for l in LABELS + ["unknown"]:
            if base.lower().startswith(l + "_") or base.lower().startswith(l + " "):
                label = l
                break
        if label is None:
            print(f"  [skip] can't parse label from: {fname}")
            continue
        result.append((os.path.join(src_dir, fname), label))
    return result


def _safe_name(s: str) -> str:
    """Replace problematic characters for a filesystem-safe name."""
    return s.replace(" ", "_").replace("/", "_").replace("\\", "_")


def _ffmpeg_to_wav(src: str, dst: str) -> None:
    """Convert any audio file to 16 kHz mono 16-bit WAV via ffmpeg."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-ar", str(SAMPLE_RATE),
        "-ac", "1",
        "-sample_fmt", "s16",
        dst,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  [warn] ffmpeg failed for {os.path.basename(src)}: {result.stderr[-200:]}")


def _load_wav_np(wav_path: str) -> np.ndarray | None:
    """Load wav -> float32 numpy array, normalised to [-1, 1]."""
    try:
        import soundfile as sf
        data, sr = sf.read(wav_path, dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = data.mean(axis=1)
        return _fix_length(data, N_SAMPLES)
    except Exception as e:
        print(f"  [warn] Could not load {wav_path}: {e}")
        return None


def _fix_length(y: np.ndarray, length: int) -> np.ndarray:
    """Crop to `length` samples around the highest-energy window, or pad.

    The original recordings are 1.5-2.5 s long while the model expects 1 s,
    so a naive center crop loses the keyword whenever the speaker said it
    near the start or end of the clip. This finds the loudest 1-second slice
    instead — robust to where in the file the speaker actually spoke.
    """
    n = len(y)
    if n < length:
        return np.pad(y, (0, length - n), mode="constant")
    if n == length:
        return y
    start = _peak_energy_offset(y, length)
    return y[start : start + length]


def _peak_energy_offset(y: np.ndarray, window: int) -> int:
    """Return the start index of the `window`-sample slice with max RMS.

    Uses the cumulative sum of squared amplitudes for an O(N) sliding sum.
    """
    sq = y.astype(np.float32) ** 2
    csum = np.concatenate(([0.0], np.cumsum(sq)))
    energy = csum[window:] - csum[:-window]   # length: n - window + 1
    return int(np.argmax(energy))


def _save_wav(y: np.ndarray, path: str) -> None:
    import soundfile as sf
    sf.write(path, y, SAMPLE_RATE, subtype="PCM_16")


def _generate_silence(
    silence_dir: str,
    converted: dict[str, list[tuple[str, np.ndarray]]],
    n_target: int,
    force: bool,
) -> None:
    """Create silence samples from: white noise, pink noise, and clipped-tails."""
    existing = len(glob.glob(os.path.join(silence_dir, "*.wav")))
    if existing >= n_target and not force:
        print(f"  [skip] {existing} silence samples already exist")
        return

    count = 0
    # White noise at low amplitude
    for i in range(n_target // 3):
        y = _RNG.normal(0, 0.01, N_SAMPLES).astype(np.float32)
        _save_wav(y, os.path.join(silence_dir, f"silence_white_{i:04d}.wav"))
        count += 1

    # Pink noise (1/f) approximation
    for i in range(n_target // 3):
        y = _pink_noise(N_SAMPLES).astype(np.float32) * 0.02
        _save_wav(y, os.path.join(silence_dir, f"silence_pink_{i:04d}.wav"))
        count += 1

    # Quiet tails clipped from real recordings
    all_audio: list[np.ndarray] = []
    for clips in converted.values():
        all_audio.extend(c for _, c in clips)
    if all_audio:
        n_audio = len(all_audio)
        for i in range(n_target - count):
            clip = all_audio[int(_RNG.integers(n_audio))]
            # take first or last 0.3s and pad with near-silence
            n_clip = int(0.3 * SAMPLE_RATE)
            tail = clip[:n_clip] * float(_RNG.uniform(0.01, 0.05))
            y = np.pad(tail, (0, N_SAMPLES - n_clip), mode="constant")
            _save_wav(y, os.path.join(silence_dir, f"silence_tail_{i:04d}.wav"))
            count += 1

    print(f"  Generated {count} silence samples")


def _pink_noise(n: int) -> np.ndarray:
    """Simple 1/f noise via IFFT of random phases with 1/sqrt(f) amplitudes."""
    f = np.fft.rfftfreq(n)
    f[0] = 1e-6
    spectrum = (1.0 / np.sqrt(f)) * np.exp(1j * _RNG.uniform(0, 2 * np.pi, len(f)))
    return np.fft.irfft(spectrum, n=n).astype(np.float32)


def _augment_offline(
    label: str,
    originals: list[tuple[str, np.ndarray]],
    dst_dir: str,
    n_aug: int,
    force: bool,
) -> None:
    """Generate n_aug augmented copies of each original sample.

    Output naming: ``aug__<orig_basename>__<jjjj>.wav``.  The double-underscore
    delimiter is what dataset.py:_group_key splits on to keep all augmented
    siblings of the same recording in one train/val/test bucket.
    """
    existing = len(glob.glob(os.path.join(dst_dir, "aug__*.wav")))
    expected = len(originals) * n_aug
    if existing >= expected and not force:
        print(f"  {label}: {existing} augmented samples already exist [skip]")
        return

    count = 0
    rng = np.random.default_rng(42)

    for base, y in originals:
        for j in range(n_aug):
            aug = _augment_one(y, rng)
            path = os.path.join(dst_dir, f"aug__{base}__{j:04d}.wav")
            _save_wav(aug, path)
            count += 1

    print(f"  {label}: generated {count} augmented samples")


def _augment_one(y: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Apply random combination of augmentations."""
    y = y.copy()

    # Time shift (always)
    shift = int(rng.integers(-TIME_SHIFT_MAX_SAMPLES, TIME_SHIFT_MAX_SAMPLES + 1))
    y = np.roll(y, shift)

    # Volume jitter (always)
    gain_db = float(rng.uniform(VOLUME_GAIN_MIN_DB, VOLUME_GAIN_MAX_DB))
    y = y * (10.0 ** (gain_db / 20.0))

    # Add white noise at random SNR
    if rng.random() < 0.7:
        snr = float(rng.uniform(5, 20))
        noise = rng.normal(0, 1, len(y)).astype(np.float32)
        sig_power = float(np.mean(y ** 2)) + 1e-10
        noise_power = float(np.mean(noise ** 2)) + 1e-10
        scale = float(np.sqrt(sig_power / (noise_power * (10 ** (snr / 10.0)))))
        y = y + scale * noise

    # Time stretch via resampling trick (+-10%)
    if rng.random() < 0.5:
        rate = float(rng.uniform(0.9, 1.1))
        new_len = int(len(y) / rate)
        indices = np.linspace(0, len(y) - 1, new_len)
        y_stretched = np.interp(indices, np.arange(len(y)), y).astype(np.float32)
        y = _fix_length(y_stretched, N_SAMPLES)

    return np.clip(y, -1.0, 1.0)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Ingest m4a recordings -> training WAVs")
    p.add_argument("--src",     required=True,
                   help="Source directory with labeled audio files (recorder_labeled/)")
    p.add_argument("--dst",     default=DATA_RAW_DIR,
                   help="Destination data/raw/ directory")
    p.add_argument("--augment", type=int, default=30,
                   help="Number of augmented copies per original (default: 30)")
    p.add_argument("--force",   action="store_true",
                   help="Overwrite existing files")
    p.add_argument("--dry-run", action="store_true",
                   help="Show what would be done without writing files")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
