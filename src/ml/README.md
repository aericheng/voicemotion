# VoiceMotion KWS — Machine Learning Training Framework

Trains the DS-CNN keyword-spotting model for VoiceMotion firmware.
Outputs `models/model_kws.c` — drop it into `src/controller/ai/model/` and rebuild.

---

## Architecture (from proposal section 2.3 / SDD section 9.3)

```
Input [1, 40, 49, 1] int8
  Conv2D(32, 10x4, stride 2x2) + BN + ReLU   -> [1, 20, 25, 32]
  x4 DS-blocks (DWConv 3x3 + PWConv 32) + BN + ReLU
  GlobalAveragePooling                         -> [1, 32]
  Dense(6)  ->  [GRASP, RELEASE, POINT, STOP, DEMO, silence]
Total: 7,366 params (~20 KB int8 — measured 2026-05-04, Option A)
```

MFCC spec (must match `src/controller/audio/mfcc.c`):

| Parameter | Value |
|---|---|
| Sample rate | 16 000 Hz |
| Frame | 25 ms / 400 samples |
| Hop | 20 ms / 320 samples |
| Frames | 49 |
| Mel bins | 40 |
| FFT | 512 (zero-padded) |
| Window | Hamming |
| Feature | [40, 49, 1] int8 symmetric (zero_point=0) |

---

## Quick Start

### 0. Prerequisites (WSL2)

```bash
# Verify GPU
nvidia-smi

# Verify Docker with GPU
docker run --rm --gpus all nvidia/cuda:12.2.0-base-ubuntu22.04 nvidia-smi
```

### 1. Build Docker image (once)

```bash
cd src/ml
make build
```

### 2. Download background noise for augmentation

```bash
make download-noise
# Downloads ~68 WAV noise files from Google Speech Commands v2 (~200 MB)
```

### 3. Upload and organize your recordings

```bash
# Option A — recordings already in labeled subdirs:
cp -r /path/to/my_wavs/* data/raw/

# Option B — flat directory with prefix names (grasp_001.wav etc.):
make prepare SRC=/mnt/c/Users/you/Downloads/my_wavs

# Option C — labelled m4a files in recorder_labeled/ (new ingestion):
python scripts/ingest_m4a.py --src ../../recorder_labeled --augment 70

# Verify dataset counts
make analyze
```

### 4. Train

```bash
make train
# ~30 min on a modern GPU for 100 epochs
# Monitor: make tensorboard -> open http://localhost:6006
```

### 5. Evaluate

```bash
make eval
# Prints accuracy + confusion matrix
# Target: >=95% on test split (SDD section 9.3)
```

### 6. Quantize to int8 TFLite

```bash
make quantize
# Outputs: models/model.tflite  (~20 KB)
# Also prints post-quantisation accuracy
```

### 7. Export to C array (firmware-ready)

```bash
make export           # writes models/model_kws.c
make deploy           # also copies into src/controller/ai/model/model_kws.c
```

### One-liner (after recordings are in place)

```bash
make pipeline
```

---

## File Layout

```
src/ml/
|-- Makefile                       all workflow targets
|-- Dockerfile                     nvidia/tensorflow:2.15-gpu
|-- docker-compose.yml             GPU + volume mounts
|-- requirements.txt
|
|-- voicemotion_kws/               Python package
|   |-- config.py                  ALL constants (must match firmware)
|   |-- audio.py                   WAV loading / resampling
|   |-- mfcc.py                    MFCC pipeline (matches CMSIS-DSP)
|   |-- augment.py                 noise + shift + volume
|   |-- dataset.py                 file scan -> tf.data.Dataset
|   |-- model.py                   DS-CNN Keras model
|   |-- train.py                   training entry point
|   |-- eval.py                    evaluation + confusion matrix
|   |-- quantize.py                TFLite int8 PTQ (SDD section 9.4)
|   `-- export.py                  .tflite -> model_kws.c (C array)
|
|-- scripts/
|   |-- ingest_m4a.py              one-shot m4a -> data/raw with augmentation
|   |-- prepare_dataset.py         organize uploaded WAVs
|   |-- download_background.py     fetch Google noise clips
|   `-- analyze_dataset.py         per-class stats
|
|-- data/
|   |-- README.md                  dataset layout spec
|   |-- raw/
|   |   |-- grasp/    *.wav        YOUR RECORDINGS GO HERE
|   |   |-- release/  *.wav
|   |   |-- point/    *.wav
|   |   |-- stop/     *.wav
|   |   |-- demo/     *.wav
|   |   |-- silence/  *.wav
|   |   `-- _background_noise_/   auto-downloaded noise
|   `-- processed/                cached MFCC .npz (gitignored)
|
`-- models/                        output (gitignored)
    |-- best_model.h5
    |-- last_model.h5
    |-- model.tflite               int8, ~20 KB
    `-- model_kws.c                firmware C array
```

---

## Firmware Integration

After `make deploy`, the file `src/controller/ai/model/model_kws.c` contains:

```c
const uint8_t model_kws_tflite[] = { ... };
const uint32_t model_kws_tflite_len = 20824u;  /* 2026-05-04 build, may drift slightly */
```

The firmware loads it via `kws_engine_init()` in `src/controller/ai/kws_engine.c`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `No GPU found` | Check `nvidia-smi` in WSL2; install `nvidia-container-toolkit` |
| Accuracy < 90% | Need >=600 samples per word; add more noise augmentation |
| Model > 48 KB | Reduce `N_MFCC` to 20 or cut DS blocks from 4 to 2 (hard limit per `config.MAX_TFLITE_SIZE_KB`) |
| MFCC mismatch on device | Confirm `PRE_EMPHASIS`, `WINDOW`, mel `htk=True` match firmware |
| Docker build fails | `make pull` first to fetch base image |

---

## Key constants — DO NOT change without updating firmware `mfcc.c`

All constants live in `voicemotion_kws/config.py`.
The parameters that **must** be identical between Python training and C firmware:
`FRAME_LEN`, `HOP_LEN`, `N_FFT`, `N_MELS`, `N_MFCC`, `N_FRAMES`, `WINDOW`, `PRE_EMPHASIS`, `MEL_F_MIN`, `MEL_F_MAX`
