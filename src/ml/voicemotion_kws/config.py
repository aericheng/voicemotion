"""
Single source of truth for all VoiceMotion KWS parameters.

CRITICAL: Any parameter under "MFCC (must match firmware)" MUST be identical
in src/controller/audio/mfcc.c — a discrepancy silently kills accuracy on device.
"""

# ─── Audio ────────────────────────────────────────────────────────────────────
SAMPLE_RATE: int = 16_000       # Hz — must match WM8978 I2S2 config (SDD §3.1)
DURATION_SEC: float = 1.0       # fixed 1-second window (ADR-007)
N_SAMPLES: int = 16_000         # SAMPLE_RATE * DURATION_SEC

# ─── MFCC  ────────────────────────────────────────────────────────────────────
# These values MUST be mirrored in firmware mfcc.c (SDD §9.2)
FRAME_LEN_MS: int = 25
HOP_LEN_MS: int = 20
FRAME_LEN: int = 400            # 25 ms × 16 kHz
HOP_LEN: int = 320              # 20 ms × 16 kHz
N_FFT: int = 512                # zero-padded for FFT
N_MELS: int = 40                # mel filterbank bins
N_MFCC: int = 40                # DCT coefficients (= N_MELS here)
N_FRAMES: int = 49              # 1 + (16000-400)//320 = 49
MEL_F_MIN: float = 0.0          # Hz
MEL_F_MAX: float = 8000.0       # Hz (Nyquist at 16 kHz)
WINDOW: str = "hamming"         # CMSIS-DSP arm_mfcc uses Hamming window
PRE_EMPHASIS: float = 0.97      # pre-emphasis coefficient

# CMVN: per-utterance mean/variance normalisation applied BEFORE quantisation.
# Firmware mfcc.c MUST implement the same normalisation.
# Range after CMVN is approximately [-4, +4]; TFLite input_scale calibrates to this.
APPLY_CMVN: bool = True

# Feature tensor shape — must match TFLM model input (SDD §9.2 "CHW格式")
FEATURE_SHAPE: tuple = (N_MFCC, N_FRAMES, 1)   # (40, 49, 1)

# ─── Labels (order = class index in model output) ─────────────────────────────
LABELS: list[str] = ["grasp", "release", "point", "stop", "demo", "silence"]
NUM_CLASSES: int = len(LABELS)
LABEL_TO_IDX: dict[str, int] = {k: i for i, k in enumerate(LABELS)}
IDX_TO_LABEL: dict[int, str] = {i: k for i, k in enumerate(LABELS)}

# Files in data/raw/_unknown_/ are loaded and mapped to this class index
UNKNOWN_MAPPED_CLASS: str = "silence"

# Firmware confidence threshold (SDD §5 state machine; ADR-004)
CONF_THRESHOLD: float = 0.85

# ─── Dataset ──────────────────────────────────────────────────────────────────
MIN_SAMPLES_PER_CLASS: int = 600    # SDD §9.1 per target word
MIN_SILENCE_SAMPLES: int = 500      # SDD §9.1

TRAIN_SPLIT: float = 0.75
VAL_SPLIT: float = 0.15
TEST_SPLIT: float = 0.10            # TRAIN + VAL + TEST = 1.0

# ─── Augmentation (SDD §9.1) ──────────────────────────────────────────────────
NOISE_SNR_MIN_DB: float = -5.0      # venue noise range
NOISE_SNR_MAX_DB: float = 10.0
TIME_SHIFT_MAX_SAMPLES: int = 1600  # ±100 ms at 16 kHz
VOLUME_GAIN_MIN_DB: float = -6.0
VOLUME_GAIN_MAX_DB: float = 6.0
AUG_NOISE_PROB: float = 0.7         # probability of adding background noise
AUG_SHIFT_PROB: float = 0.5         # probability of time-shifting
AUG_VOLUME_PROB: float = 0.5        # probability of volume jitter
AUG_SEED: int = 0                   # fixed seed → deterministic augmented cache

# ─── Training ─────────────────────────────────────────────────────────────────
BATCH_SIZE: int = 64
EPOCHS: int = 100
LEARNING_RATE: float = 1e-3
LR_DECAY_STEPS: int = 10_000
LR_DECAY_RATE: float = 0.95
EARLY_STOPPING_PATIENCE: int = 15

# ─── Paths (relative to src/ml/ working directory) ────────────────────────────
DATA_RAW_DIR: str = "data/raw"
DATA_PROCESSED_DIR: str = "data/processed"
BACKGROUND_NOISE_DIR: str = "data/raw/_background_noise_"
MODELS_DIR: str = "models"
LOGS_DIR: str = "logs"
TFLITE_PATH: str = "models/model.tflite"
C_ARRAY_PATH: str = "models/model_kws.c"

# ─── Model size budget ────────────────────────────────────────────────────────
MAX_TFLITE_SIZE_KB: int = 48        # SDD §4.1: 45 KB target, 48 KB hard limit (Option A 32ch model measured at 20.3 KB; see kws_benchmarks.md #2)
