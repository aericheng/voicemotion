"""Lock the local Python MFCC pipeline to deterministic outputs.

What this guards:
  1. Regression — any change to voicemotion_kws/mfcc.py (or the params
     in config.py it pulls from) shows up as a numerical diff against
     the saved goldens. The test fails; the developer either reverts
     or regenerates the .npy fixtures and ships both diffs.
  2. Bit-equivalence reference for the firmware C port (M3,
     src/controller/ai/mfcc.c). The C output must match these goldens
     within an agreed tolerance per signal.

Tolerance (rtol=1e-5, atol=1e-6) reflects librosa internal float64 paths
that round to float32 at the boundary; tightening below this will fail
on librosa version bumps without an actual algorithmic change.

Refresh the .npy fixtures (after a deliberate pipeline change) with:

    PYTHONPATH=scripts:src/ml python -m mfcc_golden.generate \\
        --out-dir tests/python/fixtures/goldens

conftest.py adds both PYTHONPATH entries automatically under pytest.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

# conftest.py puts scripts/ and src/ml/ on sys.path, so these resolve.
from mfcc_golden.generate import SIGNALS, synthesize
from voicemotion_kws.mfcc import compute_mfcc

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDENS_DIR = REPO_ROOT / "tests" / "python" / "fixtures" / "goldens"


@pytest.mark.parametrize(
    "name,spec",
    SIGNALS,
    ids=[name for name, _ in SIGNALS],
)
def test_mfcc_matches_golden(name: str, spec: dict) -> None:
    """Re-run the pipeline on the synthetic signal and compare to the saved golden."""
    golden_path = GOLDENS_DIR / f"{name}.npy"
    assert golden_path.exists(), (
        f"{golden_path} missing — refresh with: "
        f"`python -m mfcc_golden.generate --out-dir tests/python/fixtures/goldens`"
    )
    expected = np.load(golden_path)
    y = synthesize(spec)
    got = compute_mfcc(y)
    assert got.shape == expected.shape, (
        f"shape drift for {name}: got {got.shape}, golden {expected.shape}. "
        f"If shape change is intentional, regenerate the goldens."
    )
    np.testing.assert_allclose(got, expected, rtol=1e-5, atol=1e-6)


def test_output_is_deterministic() -> None:
    """Running compute_mfcc twice on identical input must be bit-identical.

    Catches the class of bug where a future refactor introduces a hidden
    random-seeded step (dithering, stochastic CMVN, augmentation leak).
    """
    y = synthesize(SIGNALS[0][1])
    a = compute_mfcc(y)
    b = compute_mfcc(y)
    np.testing.assert_array_equal(a, b)


def test_silence_has_minimal_dynamic_range() -> None:
    """Sanity: pure-silence input should yield a low-dynamic-range MFCC.

    Pre-emphasis-then-log on zeros is undefined without the 1e-6 floor;
    this test pins that floor to behave reasonably (CMVN then maps a
    constant signal to ~0). If a refactor removes the floor this test
    surfaces a NaN/Inf rather than the saved golden silently absorbing it.
    """
    y = synthesize({"kind": "silence"})
    feat = compute_mfcc(y)
    assert np.all(np.isfinite(feat)), "MFCC contains NaN or Inf on silence input"
    # CMVN with std == 0 hits the 1e-8 floor, so silence collapses to ~0.
    assert np.abs(feat).max() < 1e-3, (
        f"Silence MFCC unexpectedly large: max abs = {np.abs(feat).max():.3e}"
    )
