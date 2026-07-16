"""Pytest config — make scripts/ and src/ml/ importable without an install step.

`scripts/` carries the mfcc_golden helpers (Phase 6) and any standalone
host utilities. `src/ml/` is the real KWS training package — adding it
to sys.path lets `from voicemotion_kws.config import LABELS, NUM_CLASSES,
LABEL_TO_IDX` resolve, which is what the cross-layer label contract test
uses to compare Python labels against the firmware's confidence.h enum.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
ML_ROOT = REPO_ROOT / "src" / "ml"

for path in (SCRIPTS, ML_ROOT):
    s = str(path)
    if s not in sys.path:
        sys.path.insert(0, s)


def pytest_configure(config):
    """Register custom marks used in the export-integration suite so
    pytest doesn't emit a PytestUnknownMarkWarning on every run."""
    config.addinivalue_line(
        "markers",
        "slow: tests that need the heavy ONNX → TF → TFLite stack "
        "(tensorflow + onnx_tf, ~500 MB). Skip with '-m \"not slow\"'.",
    )
