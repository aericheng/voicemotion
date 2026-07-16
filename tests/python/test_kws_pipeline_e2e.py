"""End-to-end pipeline equivalence: firmware-path vs canonical Python.

The firmware (`src/controller/ai/{mfcc,kws_engine,tflm_wrapper}.{c,cc,h}`)
runs a slightly different chain than the canonical training-time pipeline
in `src/ml/voicemotion_kws/infer.py`:

    canonical (training-time):
        load_wav -> compute_mfcc (librosa STFT)
                 -> quantize int8 (model.tflite scale/zp)
                 -> TFLite Interpreter (host)
                 -> argmax + threshold

    firmware (deployed-time):
        I2S DMA -> compute_mfcc_i16 (CMSIS-DSP arm_rfft_fast_f32)
                -> quantize int8 (same scale/zp; same formula in tflm_wrapper.cc)
                -> TFLM (CMSIS-NN reference kernels)
                -> confidence_from_int8_softmax (silence veto + Q8 threshold)

Two layers we test here:

  1. **Decision-logic equivalence** (pure logic, fast, always runs)
     Given a synthetic int8 softmax vector, the firmware's
     `confidence_from_int8_softmax` (mirrored in Python) must agree with
     a clean argmax + silence-veto + threshold reference. Catches drift
     in the threshold formula, silence-veto behaviour, and Q8 reinterpret.

  2. **End-to-end label agreement on real audio** (slow, @pytest.mark.slow,
     skip if ffmpeg / TF unavailable)
     For each `.m4a` in `recorder_labeled/`, run the canonical pipeline
     and the firmware-equivalent pipeline (same TFLite model, but
     numpy-mirror MFCC instead of librosa). Assert ≥95 % label agreement.
     Failure means the C-mirror MFCC drifts enough to flip the model's
     decision on borderline samples.

Run only the fast tests:
    python -m pytest tests/python/test_kws_pipeline_e2e.py -v -m "not slow"

Run everything (needs tensorflow + ffmpeg):
    python -m pytest tests/python/test_kws_pipeline_e2e.py -v
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pytest

from voicemotion_kws.config import (
    CONF_THRESHOLD,
    LABEL_TO_IDX,
    LABELS,
    N_SAMPLES,
    NUM_CLASSES,
    SAMPLE_RATE,
    TFLITE_PATH,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDENS_DIR = REPO_ROOT / "tests" / "python" / "fixtures" / "goldens"
SILENCE_INDEX = LABEL_TO_IDX["silence"]


# ─── Reference implementations (mirror the firmware C code) ─────────────


def confidence_from_int8_softmax_py(raw_int8: np.ndarray) -> tuple[int, int, int]:
    """Pure-Python mirror of `src/controller/logic/confidence.c`'s
    `confidence_from_int8_softmax()`.

    Returns (label, confidence_q8, accepted) where label is a class index
    (KWS_LABEL_UNKNOWN = NUM_CLASSES if rejected). The firmware emits the
    threshold as Q8 (0.85 * 255 = 217); we reproduce that exactly.
    """
    assert raw_int8.shape == (NUM_CLASSES,), raw_int8.shape
    assert raw_int8.dtype == np.int8, raw_int8.dtype

    # int8 softmax (TFLite output zp=-128, scale=1/256) -> uint8 Q8 in [0,255]
    # by adding 128. firmware's confidence_from_int8_softmax does this.
    scaled = (raw_int8.astype(np.int16) + 128).astype(np.uint8)

    # argmax with strict > (ties break toward lower index)
    argmax = 0
    maxp = scaled[0]
    for i in range(1, NUM_CLASSES):
        if scaled[i] > maxp:
            maxp = scaled[i]
            argmax = i

    threshold_q8 = 217  # ceil(0.85 * 255)

    # Silence-class veto
    if argmax == SILENCE_INDEX:
        return (NUM_CLASSES, int(maxp), 0)

    # Strict > threshold
    if maxp <= threshold_q8:
        return (NUM_CLASSES, int(maxp), 0)

    return (argmax, int(maxp), 1)


def canonical_argmax_decision(
    softmax_float: np.ndarray, threshold: float = CONF_THRESHOLD
) -> tuple[int, float, int]:
    """The "natural" Python-side decision: argmax + silence-veto + float
    threshold. Used as the comparator for the firmware-equivalent path.
    """
    argmax = int(np.argmax(softmax_float))
    conf = float(softmax_float[argmax])
    if argmax == SILENCE_INDEX:
        return (NUM_CLASSES, conf, 0)
    if conf <= threshold:
        return (NUM_CLASSES, conf, 0)
    return (argmax, conf, 1)


# ─── Test 1: decision-logic equivalence (pure, always runs) ─────────────


def _to_int8_softmax(probs: np.ndarray) -> np.ndarray:
    """Quantise a float32 softmax (sums to 1) into the int8 layout that
    TFLite's int8 softmax produces: scale=1/256, zero_point=-128."""
    assert probs.shape == (NUM_CLASSES,)
    assert abs(probs.sum() - 1.0) < 1e-5, "probs must sum to 1"
    raw = np.round(probs / (1.0 / 256.0) - 128).clip(-128, 127).astype(np.int8)
    return raw


@pytest.mark.parametrize(
    "name,probs,expected_label,expected_accepted",
    [
        # all silence — should reject regardless of confidence
        ("all_silence_high",
         [0.01, 0.01, 0.01, 0.01, 0.01, 0.95],
         NUM_CLASSES, 0),
        # strong grasp signal — accept
        ("grasp_clear",
         [0.92, 0.02, 0.02, 0.02, 0.01, 0.01],
         LABEL_TO_IDX["grasp"], 1),
        # release weak — sub-threshold
        ("release_weak",
         [0.10, 0.50, 0.10, 0.10, 0.10, 0.10],
         NUM_CLASSES, 0),
        # stop strong
        ("stop_clear",
         [0.02, 0.02, 0.02, 0.90, 0.02, 0.02],
         LABEL_TO_IDX["stop"], 1),
        # comfortably below threshold (0.83 << 0.85) — rejected by both
        # paths. (Avoid prob exactly == 0.85: the float-threshold and
        # Q8-threshold representations differ by ~0.001 because Q8 = 217
        # corresponds to 217/255 ≈ 0.8510, not 0.85 exactly. Testing the
        # boundary is brittle and not the firmware's contract.)
        ("below_threshold",
         [0.83, 0.034, 0.034, 0.034, 0.034, 0.034],
         NUM_CLASSES, 0),
        # one bin past threshold
        ("just_above_threshold",
         [0.86, 0.028, 0.028, 0.028, 0.028, 0.028],
         LABEL_TO_IDX["grasp"], 1),
        # tie at top — break toward lower index (grasp wins over release)
        ("tie_grasp_release",
         [0.40, 0.40, 0.05, 0.05, 0.05, 0.05],
         NUM_CLASSES, 0),  # 0.40 still sub-threshold so rejected anyway
    ],
)
def test_confidence_decision_matches_python_argmax_logic(
    name: str, probs: list, expected_label: int, expected_accepted: int
) -> None:
    """The firmware-equivalent confidence decision (silence veto + Q8
    threshold) must agree with the natural Python argmax + threshold
    logic on synthetic softmax inputs.
    """
    probs_arr = np.array(probs, dtype=np.float64)
    raw_int8 = _to_int8_softmax(probs_arr)

    fw_label, fw_q8, fw_accepted = confidence_from_int8_softmax_py(raw_int8)
    py_label, py_conf, py_accepted = canonical_argmax_decision(probs_arr)

    assert fw_label == expected_label, (
        f"{name}: firmware path label={fw_label}, expected {expected_label}"
    )
    assert fw_accepted == expected_accepted, (
        f"{name}: firmware path accepted={fw_accepted}, expected {expected_accepted}"
    )
    assert py_label == expected_label, (
        f"{name}: canonical path label={py_label}, expected {expected_label}"
    )
    # The two paths must agree on label + accepted on every test signal —
    # that's the whole point of the equivalence proof.
    assert fw_label == py_label, (
        f"{name}: firmware {fw_label} vs canonical {py_label}"
    )
    assert fw_accepted == py_accepted


def test_q8_threshold_matches_float_threshold_at_boundary() -> None:
    """The firmware uses Q8 threshold 217 (= ceil(0.85 * 255)); the
    canonical Python uses float 0.85. They must agree at the boundary.
    Round-trip a float just above / below 0.85 through Q8 and confirm
    the firmware verdict flips at the correct float value."""
    # 217/255 = 0.8509803... — anything strictly > this gets accepted.
    for prob_grasp in [0.86, 0.87, 0.90]:
        rest = (1.0 - prob_grasp) / (NUM_CLASSES - 1)
        probs = np.array([prob_grasp] + [rest] * (NUM_CLASSES - 1), dtype=np.float64)
        raw = _to_int8_softmax(probs)
        _, _, accepted = confidence_from_int8_softmax_py(raw)
        assert accepted == 1, f"prob_grasp={prob_grasp} should accept"

    for prob_grasp in [0.84, 0.80, 0.50]:
        rest = (1.0 - prob_grasp) / (NUM_CLASSES - 1)
        probs = np.array([prob_grasp] + [rest] * (NUM_CLASSES - 1), dtype=np.float64)
        raw = _to_int8_softmax(probs)
        _, _, accepted = confidence_from_int8_softmax_py(raw)
        assert accepted == 0, f"prob_grasp={prob_grasp} should reject"


# ─── Test 2: real-audio label agreement (slow) ──────────────────────────


def _have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def _have_tf() -> bool:
    try:
        import tensorflow  # noqa: F401
        return True
    except ImportError:
        return False


def _load_m4a(path: Path) -> np.ndarray | None:
    """Decode m4a -> 16 kHz mono float32 via ffmpeg. Mirrors
    src/ml/scripts/demo_predict.py::load_m4a."""
    import soundfile as sf
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav_path = f.name
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
             "-ar", str(SAMPLE_RATE), "-ac", "1",
             "-sample_fmt", "s16", wav_path],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            return None
        data, _ = sf.read(wav_path, dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = data.mean(axis=1)
        # peak-energy 1-second crop (same as ingest_m4a)
        from voicemotion_kws.audio import _fix_length
        return _fix_length(data, N_SAMPLES)
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass


def _quantize_int8(features_f32: np.ndarray, scale: float, zp: int) -> np.ndarray:
    """Mirror tflm_wrapper.cc:: int8_val = clip(round(f / scale + zp), -128, 127)."""
    return np.round(features_f32 / scale + zp).clip(-128, 127).astype(np.int8)


def _parse_label(stem: str) -> str | None:
    base = stem.lower()
    for lbl in LABELS:
        if base.startswith(lbl + "_") or base.startswith(lbl + " "):
            return lbl
    return None


@pytest.mark.slow
def test_pipeline_label_agreement_on_real_audio() -> None:
    """Run both pipelines (canonical = librosa MFCC; firmware-equivalent =
    numpy-mirror MFCC) over recorder_labeled/*.m4a and assert ≥ 95 %
    label agreement.

    Skips cleanly if ffmpeg / tensorflow / model.tflite missing — this
    is a deployment-validation test, not a unit test.
    """
    if not _have_ffmpeg():
        pytest.skip("ffmpeg not on PATH — needed to decode .m4a")
    if not _have_tf():
        pytest.skip("tensorflow not installed")

    tflite_path = REPO_ROOT / "src" / "ml" / "models" / "model.tflite"
    if not tflite_path.exists():
        pytest.skip(f"model.tflite missing at {tflite_path}")

    audio_dir = REPO_ROOT / "recorder_labeled"
    if not audio_dir.exists():
        pytest.skip(f"recorder_labeled/ missing at {audio_dir}")

    files = sorted(audio_dir.glob("*.m4a"))
    if len(files) < 5:
        pytest.skip(f"too few audio files in {audio_dir} (got {len(files)})")

    # Lazy import — TF is heavy and we may have skipped above
    import tensorflow as tf
    from voicemotion_kws.mfcc import compute_mfcc

    # Numpy mirror — re-imported lazily to avoid cost when the test skips
    from test_mfcc_c_mirror import _mfcc_compute_mirror

    interp = tf.lite.Interpreter(model_path=str(tflite_path))
    interp.allocate_tensors()
    inp_det = interp.get_input_details()[0]
    out_det = interp.get_output_details()[0]
    inp_scale, inp_zp = inp_det["quantization"]
    out_scale, out_zp = out_det["quantization"]

    canonical_labels = []
    firmware_labels = []
    skipped = 0

    for f in files:
        audio = _load_m4a(f)
        if audio is None:
            skipped += 1
            continue

        # Canonical path: librosa MFCC
        mfcc_canon = compute_mfcc(audio).astype(np.float32)
        x_canon = _quantize_int8(
            mfcc_canon[np.newaxis, ..., np.newaxis], inp_scale, inp_zp
        )
        interp.set_tensor(inp_det["index"], x_canon)
        interp.invoke()
        out_canon = interp.get_tensor(out_det["index"])[0]
        l_canon, _, _ = confidence_from_int8_softmax_py(out_canon)
        canonical_labels.append(l_canon)

        # Firmware-equivalent path: numpy-mirror MFCC
        mfcc_mirror = _mfcc_compute_mirror(audio).astype(np.float32)
        x_mirror = _quantize_int8(
            mfcc_mirror[np.newaxis, ..., np.newaxis], inp_scale, inp_zp
        )
        interp.set_tensor(inp_det["index"], x_mirror)
        interp.invoke()
        out_mirror = interp.get_tensor(out_det["index"])[0]
        l_mirror, _, _ = confidence_from_int8_softmax_py(out_mirror)
        firmware_labels.append(l_mirror)

    if not canonical_labels:
        pytest.skip(f"all {len(files)} files failed to decode")

    matches = sum(1 for a, b in zip(canonical_labels, firmware_labels) if a == b)
    total = len(canonical_labels)
    agreement_rate = matches / total

    # Print a small summary so a test failure is diagnosable.
    print(f"\n  {matches}/{total} agree, {skipped} skipped.")
    if matches < total:
        print(f"  Disagreements:")
        for f, a, b in zip(files, canonical_labels, firmware_labels):
            if a != b:
                print(f"    {f.name:60s}  canon={a}  fw={b}")

    assert agreement_rate >= 0.95, (
        f"pipeline label agreement {agreement_rate:.1%} < 95 %; "
        "MFCC mirror or quant arithmetic likely drifts on borderline samples"
    )


# ─── Pre-Phase-8 verification — float32 mirror + reference kernels ──────


def _mfcc_compute_mirror_f32(audio: np.ndarray) -> np.ndarray:
    """Pure-numpy translation of mfcc.c::mfcc_compute(), but with all
    intermediates in **float32** instead of float64.

    Why this exists: the existing test_mfcc_c_mirror runs in float64
    (matches librosa's internal precision and the goldens). The
    on-target firmware uses CMSIS-DSP `arm_rfft_fast_f32` which is
    float32 throughout. The float32-numpy result is the closest
    pre-Phase-8 prediction of what CMSIS-DSP will produce — same
    algorithm, same precision class, just using numpy's FFT instead
    of CMSIS-DSP's Cooley-Tukey-with-twiddle-tables.

    If the float32 mirror still matches goldens within an agreed
    relaxed tolerance, the firmware likely will too. If float32 already
    drifts hard, that's our warning before we even flash.
    """
    audio = np.asarray(audio, dtype=np.float32)
    assert audio.shape == (N_SAMPLES,)

    from voicemotion_kws.config import (
        FRAME_LEN, HOP_LEN, MEL_F_MAX, MEL_F_MIN, N_FFT, N_FRAMES,
        N_MELS, N_MFCC, PRE_EMPHASIS, SAMPLE_RATE,
    )

    # Hamming + mel + DCT in float32.
    n = np.arange(FRAME_LEN, dtype=np.float32)
    hamming = (np.float32(0.54) - np.float32(0.46) *
               np.cos(np.float32(2.0) * np.float32(np.pi) * n / np.float32(FRAME_LEN))).astype(np.float32)

    n_bins = N_FFT // 2 + 1
    boundaries_mel = np.linspace(
        2595.0 * np.log10(1.0 + MEL_F_MIN / 700.0),
        2595.0 * np.log10(1.0 + MEL_F_MAX / 700.0),
        N_MELS + 2,
    ).astype(np.float32)
    boundaries_hz = (700.0 * (10.0 ** (boundaries_mel / 2595.0) - 1.0)).astype(np.float32)
    bin_freqs = (np.arange(n_bins, dtype=np.float32) * (np.float32(SAMPLE_RATE) / np.float32(N_FFT)))

    fb = np.zeros((N_MELS, n_bins), dtype=np.float32)
    for m in range(N_MELS):
        f_low, f_center, f_high = boundaries_hz[m : m + 3]
        for k in range(n_bins):
            f = bin_freqs[k]
            if f <= f_low or f >= f_high:
                w = np.float32(0.0)
            elif f <= f_center:
                w = (f - f_low) / (f_center - f_low)
            else:
                w = (f_high - f) / (f_high - f_center)
            fb[m, k] = np.float32(max(0.0, w))

    dct_tbl = np.zeros((N_MFCC, N_MELS), dtype=np.float32)
    c0 = np.float32(np.sqrt(1.0 / N_MELS))
    ck = np.float32(np.sqrt(2.0 / N_MELS))
    for k in range(N_MFCC):
        scale = c0 if k == 0 else ck
        for m in range(N_MELS):
            angle = np.float32(np.pi) * np.float32(k) * np.float32(2 * m + 1) / np.float32(2 * N_MELS)
            dct_tbl[k, m] = scale * np.cos(angle).astype(np.float32)

    log_floor = np.float32(1e-6)
    win_pad = (N_FFT - FRAME_LEN) // 2
    pre_emph = np.float32(PRE_EMPHASIS)

    mfcc = np.zeros((N_MFCC, N_FRAMES), dtype=np.float32)
    for f in range(N_FRAMES):
        offset = f * HOP_LEN
        padded = np.zeros(N_FFT, dtype=np.float32)
        for kk in range(FRAME_LEN):
            audio_idx = offset + win_pad + kk
            if audio_idx == 0:
                x = audio[0]
            elif audio_idx < N_SAMPLES:
                x = audio[audio_idx] - pre_emph * audio[audio_idx - 1]
            else:
                x = np.float32(0.0)
            padded[win_pad + kk] = (x * hamming[kk]).astype(np.float32)

        # numpy.fft.rfft promotes to float64 internally on float32 input.
        # Cast result back to float32 to keep the mirror pure-fp32.
        spectrum = np.fft.rfft(padded).astype(np.complex64)
        power = (spectrum.real.astype(np.float32) ** 2 +
                 spectrum.imag.astype(np.float32) ** 2)

        mel_e = (fb @ power).astype(np.float32)
        log_mel = np.log(np.maximum(mel_e, log_floor)).astype(np.float32)
        mfcc[:, f] = (dct_tbl @ log_mel).astype(np.float32)

    mean = mfcc.mean(axis=1, keepdims=True).astype(np.float32)
    std = (mfcc.std(axis=1, keepdims=True) + np.float32(1e-8)).astype(np.float32)
    return ((mfcc - mean) / std).astype(np.float32)


@pytest.mark.parametrize(
    "name,spec",
    [
        ("sine_440hz_1s",    {"kind": "sine", "freq": 440.0, "amp": 0.5}),
        ("sine_1000hz_1s",   {"kind": "sine", "freq": 1000.0, "amp": 0.5}),
        ("sine_2000hz_1s",   {"kind": "sine", "freq": 2000.0, "amp": 0.5}),
        ("silence_1s",       {"kind": "silence"}),
        ("chirp_200_4000hz", {"kind": "chirp", "f0": 200.0, "f1": 4000.0, "amp": 0.5}),
    ],
    ids=lambda x: x.get("kind", "") if isinstance(x, dict) else x,
)
def test_mfcc_float32_mirror_predicts_firmware_drift(
    name: str, spec: dict
) -> None:
    """The float32-throughout mirror estimates how much CMSIS-DSP's
    arm_rfft_fast_f32 will drift from the librosa-float64 goldens. If
    this fails by a wide margin, the firmware will too — better to know
    BEFORE flashing.

    Tolerance: 5e-2 (50× looser than the float64 mirror's 5e-3, but
    much tighter than label-flipping territory). Empirically, float32
    accumulated rounding over 49 frames × 257 FFT bins lands in this
    range.
    """
    from mfcc_golden.generate import synthesize
    golden_path = GOLDENS_DIR / f"{name}.npy"
    if not golden_path.exists():
        pytest.skip(f"golden {name} not generated yet")
    golden = np.load(golden_path).astype(np.float32)

    audio = synthesize(spec)
    mine = _mfcc_compute_mirror_f32(audio)

    assert mine.shape == golden.shape

    if name.startswith("silence"):
        atol = 5e-2  # silence's CMVN is unstable; allow more drift
    else:
        atol = 5e-2

    diff = np.abs(mine - golden)
    max_abs = float(diff.max())
    mean_abs = float(diff.mean())
    print(f"\n  {name:24}  max_abs={max_abs:.6f}  mean_abs={mean_abs:.6f}")
    assert max_abs < atol, (
        f"{name}: float32 mirror drifts {max_abs:.6f} > tol {atol} from float64 "
        f"goldens. CMSIS-DSP arm_rfft_fast_f32 in firmware is likely to drift "
        f"similarly or more — investigate before flashing."
    )


@pytest.mark.slow
def test_pipeline_label_agreement_with_ref_kernels() -> None:
    """Re-run the e2e label-agreement test forcing TFLite to use
    BUILTIN_REF (reference kernels, no XNNPACK delegate). TFLite's
    reference kernels are the SAME source as TFLM's reference kernels
    (`tensorflow/lite/kernels/` is shared via `TFL_CC_SRCS` in TFLM's
    sources.inc). So this is the highest-fidelity pre-Phase-8 prediction
    of TFLM behavior.

    The earlier `test_pipeline_label_agreement_on_real_audio` used
    AUTO resolver, which silently activates XNNPACK on host x86 — that
    can do op fusions and SIMD that TFLM never does on M4F.

    Specifically targets the MEAN-op rounding worry from the post-fix
    review: int8 reduce_mean has implementation-defined rounding modes
    on borderline activations. If host XNNPACK + reference disagree,
    that's the first place we'll see it.
    """
    if not _have_ffmpeg():
        pytest.skip("ffmpeg not on PATH")
    if not _have_tf():
        pytest.skip("tensorflow not installed")
    tflite_path = REPO_ROOT / "src" / "ml" / "models" / "model.tflite"
    if not tflite_path.exists():
        pytest.skip(f"model.tflite missing at {tflite_path}")
    audio_dir = REPO_ROOT / "recorder_labeled"
    if not audio_dir.exists():
        pytest.skip(f"recorder_labeled/ missing at {audio_dir}")
    files = sorted(audio_dir.glob("*.m4a"))
    if len(files) < 5:
        pytest.skip(f"too few audio files (got {len(files)})")

    import tensorflow as tf
    from voicemotion_kws.mfcc import compute_mfcc
    from test_mfcc_c_mirror import _mfcc_compute_mirror

    # Force reference kernels — same code path as TFLM uses on M4F.
    interp = tf.lite.Interpreter(
        model_path=str(tflite_path),
        experimental_op_resolver_type=tf.lite.experimental.OpResolverType.BUILTIN_REF,
    )
    interp.allocate_tensors()
    inp_det = interp.get_input_details()[0]
    out_det = interp.get_output_details()[0]
    inp_scale, inp_zp = inp_det["quantization"]

    canonical_labels = []
    firmware_labels = []
    skipped = 0

    for f in files:
        audio = _load_m4a(f)
        if audio is None:
            skipped += 1
            continue

        mfcc_canon = compute_mfcc(audio).astype(np.float32)
        x_canon = _quantize_int8(
            mfcc_canon[np.newaxis, ..., np.newaxis], inp_scale, inp_zp
        )
        interp.set_tensor(inp_det["index"], x_canon)
        interp.invoke()
        out_canon = interp.get_tensor(out_det["index"])[0]
        l_canon, _, _ = confidence_from_int8_softmax_py(out_canon)
        canonical_labels.append(l_canon)

        mfcc_mirror = _mfcc_compute_mirror(audio).astype(np.float32)
        x_mirror = _quantize_int8(
            mfcc_mirror[np.newaxis, ..., np.newaxis], inp_scale, inp_zp
        )
        interp.set_tensor(inp_det["index"], x_mirror)
        interp.invoke()
        out_mirror = interp.get_tensor(out_det["index"])[0]
        l_mirror, _, _ = confidence_from_int8_softmax_py(out_mirror)
        firmware_labels.append(l_mirror)

    if not canonical_labels:
        pytest.skip(f"all {len(files)} files failed to decode")

    matches = sum(1 for a, b in zip(canonical_labels, firmware_labels) if a == b)
    total = len(canonical_labels)
    agreement_rate = matches / total
    print(f"\n  ref-kernels: {matches}/{total} agree, {skipped} skipped.")
    if matches < total:
        print("  Disagreements:")
        for fp, a, b in zip(files, canonical_labels, firmware_labels):
            if a != b:
                print(f"    {fp.name:60s}  canon={a}  fw={b}")

    assert agreement_rate >= 0.95, (
        f"reference-kernels label agreement {agreement_rate:.1%} < 95 %"
    )
