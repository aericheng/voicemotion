#!/usr/bin/env bash
# One-shot WSL2 environment setup for VoiceMotion KWS training.
# Run once from the src/ml/ directory:
#   bash setup_wsl2.sh
set -e

VENV_DIR="$HOME/voicemotion_venv"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "=== [1/4] System packages ==="
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
    ffmpeg libsndfile1 python3-venv python3-pip git wget

echo ""
echo "=== [2/4] Python venv at $VENV_DIR ==="
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi
source "$VENV_DIR/bin/activate"
pip install --upgrade pip wheel setuptools -q

echo ""
echo "=== [3/4] Python packages ==="
# Install TF with bundled CUDA libs for native WSL2 GPU. The version MUST
# match requirements.txt or we'd end up with two TF versions fighting each
# other (one from [and-cuda] extras, one pinned by -r requirements.txt).
TF_VERSION="$(grep -E '^tensorflow==' requirements.txt | head -1 | cut -d= -f3)"
if [ -z "$TF_VERSION" ]; then
    echo "ERROR: tensorflow pin not found in requirements.txt" >&2
    exit 1
fi
pip install "tensorflow[and-cuda]==${TF_VERSION}" -q
# Then everything else from the canonical requirements file (TF will be a
# no-op reinstall against the same pin).
pip install -r requirements.txt -q

echo ""
echo "=== [4/4] Verify ==="
python3 -c "
import tensorflow as tf
import librosa, soundfile, numpy as np
gpus = tf.config.list_physical_devices('GPU')
print(f'TensorFlow {tf.__version__}')
print(f'librosa {librosa.__version__}')
print(f'GPU(s): {[g.name for g in gpus] or \"NONE — will train on CPU\"}')
"

echo ""
echo "=== Setup complete ==="
echo "Activate venv:  source $VENV_DIR/bin/activate"
echo ""
echo "Next steps:"
echo "  cd $PROJECT_DIR"
echo "  source $VENV_DIR/bin/activate"
echo "  python scripts/ingest_m4a.py --src ../../recorder_labeled"
echo "  python -m voicemotion_kws.train"
