# VoiceMotion KWS — training convenience targets
# Run inside Docker (make docker-train) or directly in WSL2 venv.
#
# Typical workflow:
#   make build            <- build Docker image (once)
#   make download-noise   <- get Google Speech Commands background noise
#   make prepare SRC=/mnt/c/path/to/uploaded/wavs   <- organize uploaded WAVs
#   make analyze          <- check dataset counts
#   make train            <- train model (~30 min on GPU)
#   make eval             <- evaluate on test split
#   make quantize         <- convert to int8 TFLite
#   make export           <- generate models/model_kws.c
#   make deploy           <- copy model_kws.c to firmware + rebuild firmware

SHELL := /bin/bash
DC := docker compose
PYTHON := python

.PHONY: build pull train eval quantize export deploy \
        download-noise prepare analyze tensorboard clean help

# --- Docker ------------------------------------------------------------------

build:
	$(DC) build

pull:
	docker pull tensorflow/tensorflow:2.15.0-gpu

# --- Workflow targets (run inside container) --------------------------------

download-noise:
	$(DC) run --rm train $(PYTHON) scripts/download_background.py

prepare:
	@if [ -z "$(SRC)" ]; then echo "Usage: make prepare SRC=/path/to/wavs"; exit 1; fi
	$(DC) run --rm -v $(SRC):/upload:ro train \
	    $(PYTHON) scripts/prepare_dataset.py --src /upload

analyze:
	$(DC) run --rm train $(PYTHON) scripts/analyze_dataset.py

train:
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.train $(ARGS)

eval:
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.eval $(ARGS)

quantize:
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.quantize $(ARGS)

export:
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.export $(ARGS)

# Export AND copy model_kws.c into firmware src tree
deploy: export
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.export --copy-to-firmware
	@echo "Run 'make -C ../controller' to rebuild firmware"

infer:
	@if [ -z "$(WAV)" ]; then echo "Usage: make infer WAV=path/to/file.wav [LABEL=grasp]"; exit 1; fi
	$(DC) run --rm train $(PYTHON) -m voicemotion_kws.infer $(WAV) $(if $(LABEL),--label $(LABEL),)

tensorboard:
	$(DC) run --rm -p 6006:6006 train tensorboard --logdir logs --host 0.0.0.0

# --- Full pipeline (one command) --------------------------------------------
pipeline: download-noise train eval quantize deploy
	@echo "Full pipeline done. Firmware model is ready."

# --- Cleanup ----------------------------------------------------------------
clean-cache:
	rm -rf data/processed/

clean-models:
	rm -rf models/ logs/

clean: clean-cache
	$(DC) down --rmi local

# --- Help -------------------------------------------------------------------
help:
	@echo ""
	@echo "VoiceMotion KWS Training"
	@echo "------------------------"
	@echo "  make build           build Docker image"
	@echo "  make download-noise  download Google Speech Commands noise"
	@echo "  make prepare SRC=..  organize uploaded WAVs into data/raw/"
	@echo "  make analyze         check dataset counts / durations"
	@echo "  make train           train DS-CNN (GPU accelerated)"
	@echo "  make eval            evaluate on test split"
	@echo "  make quantize        convert to int8 TFLite (SDD section 9.4)"
	@echo "  make export          generate models/model_kws.c"
	@echo "  make deploy          export + copy to firmware src"
	@echo "  make infer WAV=..    test TFLite model on one WAV file"
	@echo "  make tensorboard     launch TensorBoard on :6006"
	@echo "  make pipeline        run everything in sequence"
	@echo ""
	@echo "Pass extra args: make train ARGS='--epochs 50 --batch-size 32'"
	@echo ""
