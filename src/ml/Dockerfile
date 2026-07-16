# VoiceMotion KWS training container
# Base: official TF 2.15 GPU image (CUDA 12.2, cuDNN 8.9)
FROM tensorflow/tensorflow:2.15.0-gpu

WORKDIR /workspace

# System deps for librosa (audio I/O)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 ffmpeg wget curl git \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Copy project
COPY . /workspace/

# Default: drop into bash so user can run make targets
CMD ["/bin/bash"]
