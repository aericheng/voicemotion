"""Cross-layer contract test: Python training labels must agree with the
firmware's `src/controller/logic/confidence.h` KWS_IDX_* layout.

The on-device `confidence_decide()` casts the argmax of the model output
directly to `kws_label_t` (see src/controller/logic/confidence.c). So if
the Python training class order ever drifts from the C enum order, the
robot does the wrong thing at the wrong moment with high confidence —
the worst kind of silent failure. This test parses confidence.h and
asserts the two representations match symbol-for-symbol.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

# The original `training.labels` module from arete-sleep-404/makentu-2026-panjit
# was a Phase-1 GSC v2 placeholder mapping ("go" -> GRASP, "yes" -> RELEASE,
# ...). KWS v0.2 trains directly on Mandarin self-recordings, so the live
# source of truth is now src/ml/voicemotion_kws/config.py. conftest.py adds
# `src/ml/` to sys.path so this import resolves.
from voicemotion_kws.config import (
    LABELS,
    LABEL_TO_IDX,
    NUM_CLASSES,
)

# Adapter: re-expose the names the original mp/main contract test used.
SILENCE_INDEX = LABEL_TO_IDX["silence"]


REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIDENCE_H = REPO_ROOT / "src" / "controller" / "logic" / "confidence.h"


def _parse_int_literal(raw: str) -> int:
    """Accept both decimal (`0`, `5U`) and C hex (`0x00`, `0xFFu`) forms.
    Used so the regex below can stay future-proof if confidence.h ever
    switches to hex constants — a plain `int(raw, 10)` would raise on
    `0x05` and silently skip the entry, defeating the whole contract."""
    raw = raw.rstrip("uUlL")
    return int(raw, 0)   # base=0 -> auto-detect 0x..., 0o..., decimal


def _assert_confidence_h_present() -> None:
    """Hard assert, not skip. This parser backs the cross-layer safety
    contract — silently skipping when the header goes missing would hide
    exactly the regression we're trying to guard against (header deleted
    in a refactor → CI stays green → firmware softmax index drift ships
    to demo day). If the header really moves, update this path rather
    than re-enabling the skip."""
    assert CONFIDENCE_H.exists(), (
        f"{CONFIDENCE_H} missing — the contract between Python labels "
        f"and firmware confidence_decide() cannot be verified. If the "
        f"header legitimately moved, update CONFIDENCE_H at the top of "
        f"this file; do NOT re-introduce a pytest.skip here."
    )


def _parse_kws_idx_constants() -> dict[str, int]:
    """Return {'GRASP': 0, 'RELEASE': 1, ...} from confidence.h. Regex
    accepts both decimal (`0`, `5U`) and hex (`0x00`, `0xFFu`) literal
    forms so a future switch to hex-valued KWS_IDX_* constants doesn't
    silently drop entries. Trailing comments (`/* ... */` or `//`) are
    ignored."""
    _assert_confidence_h_present()
    text = CONFIDENCE_H.read_text()
    pat = re.compile(
        r"^\s*#define\s+KWS_IDX_([A-Z]+)\s+"
        r"(0[xX][0-9A-Fa-f]+|\d+)[uUlL]*"
        r"\s*(?:/\*.*?\*/|//.*)?\s*$",
        re.MULTILINE,
    )
    return {m.group(1): _parse_int_literal(m.group(2))
            for m in pat.finditer(text)}


def _parse_kws_model_class_count() -> int:
    """Return the value of `#define KWS_MODEL_CLASS_COUNT` from
    confidence.h. Raises AssertionError if the header is missing (same
    rationale as _parse_kws_idx_constants — silent skip would hide the
    contract regression)."""
    _assert_confidence_h_present()
    text = CONFIDENCE_H.read_text()
    m = re.search(
        r"#define\s+KWS_MODEL_CLASS_COUNT\s+"
        r"(0[xX][0-9A-Fa-f]+|\d+)[uUlL]*",
        text,
    )
    assert m is not None, (
        f"{CONFIDENCE_H} missing KWS_MODEL_CLASS_COUNT — contract with "
        f"voicemotion_kws.config.NUM_CLASSES cannot be verified."
    )
    return _parse_int_literal(m.group(1))


def test_confidence_h_parser_finds_constants():
    """Parser smoke: if this fails, the regex above has regressed even
    though the header is perfectly valid C."""
    d = _parse_kws_idx_constants()
    assert set(d.keys()) >= {"GRASP", "RELEASE", "POINT", "STOP", "DEMO", "SILENCE"}


def test_class_count_matches_header():
    """`NUM_CLASSES` (Python) == `KWS_MODEL_CLASS_COUNT` (C)."""
    c_count = _parse_kws_model_class_count()
    assert NUM_CLASSES == c_count, (
        f"Python NUM_CLASSES={NUM_CLASSES} ≠ C KWS_MODEL_CLASS_COUNT={c_count}. "
        f"The model's softmax axis would be wrong-size at inference."
    )


def test_label_indices_match_confidence_h_order():
    """Each Python label in voicemotion_kws.config.LABELS must map to the
    same index as the corresponding KWS_IDX_* constant in confidence.h.
    The model's softmax axis index EQUALS the C enum value; flipping the
    order in either file without the other is the whole class of bug this
    test guards.

    KWS v0.2 reality: Mandarin self-recorded keywords. The Python label
    string (lowercase, e.g. "grasp") matches the position of the C
    KWS_IDX_* constant (uppercase, e.g. KWS_IDX_GRASP) one-for-one.
    """
    c = _parse_kws_idx_constants()
    expected_layout = [
        ("GRASP",   "grasp"),
        ("RELEASE", "release"),
        ("POINT",   "point"),
        ("STOP",    "stop"),
        ("DEMO",    "demo"),
        ("SILENCE", "silence"),
    ]
    for cmd_name, label_name in expected_layout:
        assert cmd_name in c, f"confidence.h missing KWS_IDX_{cmd_name}"
        assert label_name in LABEL_TO_IDX, (
            f"voicemotion_kws.config.LABELS missing {label_name!r} for {cmd_name}"
        )
        assert LABEL_TO_IDX[label_name] == c[cmd_name], (
            f"{cmd_name}: config.py says {LABEL_TO_IDX[label_name]}, "
            f"confidence.h says {c[cmd_name]}. Demo-day disaster waiting to happen."
        )


def test_silence_index_matches_header():
    c = _parse_kws_idx_constants()
    assert "SILENCE" in c, "confidence.h missing KWS_IDX_SILENCE"
    assert SILENCE_INDEX == c["SILENCE"], (
        f"Python SILENCE_INDEX={SILENCE_INDEX} ≠ C KWS_IDX_SILENCE={c['SILENCE']}"
    )


def test_no_python_index_exceeds_header_count():
    """A defensive check: every class index in voicemotion_kws.config.LABELS
    (commands + silence) must be strictly less than NUM_CLASSES /
    KWS_MODEL_CLASS_COUNT. Catches off-by-one bugs in label-to-index maps
    before they surface as out-of-bounds softmax reads on-device."""
    for label, idx in LABEL_TO_IDX.items():
        assert 0 <= idx < NUM_CLASSES, (
            f"label {label!r} -> index {idx} outside 0..{NUM_CLASSES - 1}"
        )
