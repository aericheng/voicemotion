# Dataset Layout

Place your recording WAV files here. All files must be **16 kHz, 16-bit, mono, ~1 second**.

```
data/raw/
├── grasp/              ← ≥600 recordings of "grasp"
├── release/            ← ≥600 recordings of "release"
├── point/              ← ≥600 recordings of "point"
├── stop/               ← ≥600 recordings of "stop"
├── demo/               ← ≥600 recordings of "demo"
├── silence/            ← ≥500 recordings of silence / background
├── _background_noise_/ ← long WAV noise files for augmentation (auto-downloaded)
└── _unknown_/          ← optional: random English words, maps to silence class
```

## Quick setup

```bash
# 1. Download background noise (2.3 GB Google Speech Commands)
make download-noise

# 2. Place your recordings in the subdirs above, then verify:
make analyze

# 3. Train
make train
```

## Recording spec

| Parameter | Value |
|---|---|
| Sample rate | 16 000 Hz |
| Bit depth | 16-bit |
| Channels | mono |
| Duration | exactly 1.0 second |
| Format | WAV (PCM) |

> Tip: Any sample rate will be auto-resampled on load, but recording at 16 kHz avoids quality loss.

## Per-class target (SDD §9.1)

| Class | Min samples | Notes |
|---|---|---|
| grasp | 600 | Various speakers, distances, speeds |
| release | 600 | |
| point | 600 | |
| stop | 600 | |
| demo | 600 | |
| silence | 500 | Room noise, breathing, background |
| _unknown_ | optional | Improves rejection of non-target words |

## What the pipeline does with `_background_noise_`

During training, random noise clips are mixed into every sample at a random SNR between
**-5 dB and +10 dB** (SDD §9.1 — simulates the MakeNTU competition hall noise environment).
