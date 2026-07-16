"""Generate MFCC golden tensors from voicemotion_kws.mfcc.

Re-run after any deliberate change to the local MFCC pipeline:

    PYTHONPATH=scripts:src/ml python -m mfcc_golden.generate \\
        [--out-dir tests/python/fixtures/goldens]

`scripts/` and `src/ml/` need to be on PYTHONPATH so `mfcc_golden`,
`voicemotion_kws.config`, and `voicemotion_kws.mfcc` resolve. tests/python/
conftest.py wires both up automatically when running under pytest.

Reproducibility:
  - Signals come from a fixed numpy recipe, no random state.
  - The MFCC pipeline is deterministic (asserted by
    tests/python/test_mfcc_golden::test_output_is_deterministic).
  - Any change to the MFCC constants or pipeline → diff in the .npy
    fixtures, which surfaces as a failed pytest run + a git diff.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from voicemotion_kws.config import N_SAMPLES, SAMPLE_RATE
from voicemotion_kws.mfcc import compute_mfcc


# Fixed test signals. Add new entries rather than editing existing ones —
# editing in place silently invalidates the historical record the C-port
# diff (M3) compares against.
SIGNALS: list[tuple[str, dict]] = [
    ("sine_440hz_1s",    {"kind": "sine",    "freq": 440.0,  "amp": 0.5}),
    ("sine_1000hz_1s",   {"kind": "sine",    "freq": 1000.0, "amp": 0.5}),
    ("sine_2000hz_1s",   {"kind": "sine",    "freq": 2000.0, "amp": 0.5}),
    ("silence_1s",       {"kind": "silence"}),
    ("chirp_200_4000hz", {"kind": "chirp",   "f0": 200.0, "f1": 4000.0, "amp": 0.5}),
]


def synthesize(spec: dict, n_samples: int = N_SAMPLES, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Produce float32 mono audio in [-1.0, 1.0] from a spec dict.

    All arithmetic is forced to float32 so platform-dependent NEP-50
    Python-scalar promotion can't drift output between runs / hosts.
    """
    if spec["kind"] == "silence":
        return np.zeros(n_samples, dtype=np.float32)
    t = np.arange(n_samples, dtype=np.float32) / np.float32(sr)
    amp = np.float32(spec.get("amp", 0.5))
    if spec["kind"] == "sine":
        freq = np.float32(spec["freq"])
        return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    if spec["kind"] == "chirp":
        f0 = np.float32(spec["f0"])
        f1 = np.float32(spec["f1"])
        seconds = np.float32(n_samples) / np.float32(sr)
        k = (f1 - f0) / seconds
        phase = 2 * np.pi * (f0 * t + np.float32(0.5) * k * t * t)
        return (amp * np.sin(phase)).astype(np.float32)
    raise ValueError(f"unknown signal kind: {spec['kind']!r}")


def generate_all(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, spec in SIGNALS:
        y = synthesize(spec)
        feat = compute_mfcc(y)   # (N_MFCC, N_FRAMES) = (40, 49)
        path = out_dir / f"{name}.npy"
        np.save(path, feat)
        written.append(path)
    return written


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2]
        / "tests" / "python" / "fixtures" / "goldens",
        help="Destination for .npy goldens (default: tests/python/fixtures/goldens/)",
    )
    args = p.parse_args()
    paths = generate_all(args.out_dir)
    for path in paths:
        a = np.load(path)
        print(f"  {path.name:24s} shape={a.shape} dtype={a.dtype} "
              f"range=[{a.min():+.3f}, {a.max():+.3f}]")
    print(f"Wrote {len(paths)} goldens to {args.out_dir}")


if __name__ == "__main__":
    main()
