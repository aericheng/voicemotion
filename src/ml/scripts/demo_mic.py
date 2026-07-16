"""Live microphone demo for the VoiceMotion KWS model.

Press ENTER to record from the default mic, then see the prediction.
Press 'q' + ENTER (or Ctrl+C) to quit.

The model itself sees a fixed 1-second clip. By default we record longer
(--duration 3.0s) and slide a 1-second window over the recording, picking
the highest-energy slice — so you can speak naturally without timing the
keyword to the recording window.

Usage:
    python scripts/demo_mic.py
    python scripts/demo_mic.py --duration 3.0         # speak window in seconds
    python scripts/demo_mic.py --device 5             # specific mic by index
    python scripts/demo_mic.py --threshold 0.50       # override fire threshold
    python scripts/demo_mic.py --list-devices         # list mics and exit
"""
from __future__ import annotations

import argparse
import os
import sys
import time

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

import numpy as np
import sounddevice as sd
import tensorflow as tf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from voicemotion_kws.config import (
    LABELS, TFLITE_PATH, CONF_THRESHOLD, SAMPLE_RATE, N_SAMPLES,
)
from voicemotion_kws.audio import _fix_length
from voicemotion_kws.mfcc import compute_mfcc


def list_devices() -> None:
    print("Available input devices:")
    default = sd.default.device
    try:
        default_in = int(default[0])
    except (TypeError, IndexError):
        default_in = int(default)
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            mark = "*" if i == default_in else " "
            print(f"  {mark} [{i:2d}] {d['name'][:55]:55s}  ch={d['max_input_channels']}  sr={int(d['default_samplerate'])}")
    print()
    print("(* = system default. Use --device <N> to pick a specific one.)")


def main(args: argparse.Namespace) -> None:
    if args.list_devices:
        list_devices()
        return

    if not os.path.exists(args.model):
        print(f"error: model not found: {args.model}")
        print("       run 'python -m voicemotion_kws.quantize' first")
        sys.exit(1)

    interp = tf.lite.Interpreter(model_path=args.model)
    interp.allocate_tensors()
    inp = interp.get_input_details()[0]
    out = interp.get_output_details()[0]
    inp_scale, inp_zp = inp["quantization"]
    out_scale, out_zp = out["quantization"]

    # Pick device: explicit > default. sd.default.device may be an int OR a
    # tuple-like (input, output) pair (sounddevice's _InputOutputPair isn't a
    # list/tuple subclass, so isinstance(..., (list,tuple)) misses it).
    if args.device is not None:
        dev_idx = args.device
    else:
        default = sd.default.device
        try:
            dev_idx = int(default[0])
        except (TypeError, IndexError):
            dev_idx = int(default)
    dev_info = sd.query_devices(dev_idx)
    record_samples = max(N_SAMPLES, int(round(args.duration * SAMPLE_RATE)))
    record_seconds = record_samples / SAMPLE_RATE

    print(f"Using mic [{dev_idx}] {dev_info['name']}")
    print(f"Threshold: {args.threshold:.2f}  (firmware default {CONF_THRESHOLD:.2f})")
    print(f"Record window: {record_seconds:.1f}s  (model sees the loudest 1.0s slice)")
    print()
    print(f"Press ENTER to record {record_seconds:.1f}s.   'q' + ENTER (or Ctrl+C) to quit.")
    print("Speak the keyword anywhere in the window — you don't need to time it.")
    print()

    try:
        while True:
            try:
                user = input(">>> [ENTER to record, q to quit] ")
            except EOFError:
                break
            if user.strip().lower() == "q":
                break

            # Countdown + record
            for n in (3, 2, 1):
                sys.stdout.write(f"\r  recording in {n}... ")
                sys.stdout.flush()
                time.sleep(0.4)
            sys.stdout.write("\r  >>> RECORDING <<<      \n")
            sys.stdout.flush()

            audio = sd.rec(
                record_samples, samplerate=SAMPLE_RATE,
                channels=1, dtype="float32", device=dev_idx,
            )
            sd.wait()
            y_full = audio.flatten()

            # VAD gate over the full window — silence class is undertrained
            # (only 500 synthetic samples), so for real-world ambient the
            # model will confidently fire on a random keyword. Real firmware
            # does the same gate before invoking the network.
            peak = float(np.abs(y_full).max())
            if peak < args.vad_peak:
                print(f"  [VAD] peak={peak:.3f} < {args.vad_peak:.3f} -> silence (no speech)")
                continue

            # Pick the loudest 1-sec slice — same crop _fix_length uses, but
            # we also need start_idx so we can show the user which segment
            # the model actually saw.
            if record_samples > N_SAMPLES:
                sq = y_full.astype(np.float32) ** 2
                csum = np.concatenate(([0.0], np.cumsum(sq)))
                energy = csum[N_SAMPLES:] - csum[:-N_SAMPLES]
                start_idx = int(np.argmax(energy))
                y = y_full[start_idx : start_idx + N_SAMPLES]
                t0 = start_idx / SAMPLE_RATE
                print(f"  picked loudest 1.00s window: {t0:.2f}s -> {t0 + 1.0:.2f}s "
                      f"of {record_seconds:.1f}s recording")
            else:
                y = _fix_length(y_full, N_SAMPLES)
            feat = compute_mfcc(y)[..., np.newaxis]
            x = feat[np.newaxis, ...].astype(np.float32)

            if inp_scale > 0:
                x_int8 = np.round(x / inp_scale + inp_zp).clip(-128, 127).astype(np.int8)
            else:
                x_int8 = x.astype(np.int8)

            interp.set_tensor(inp["index"], x_int8)
            interp.invoke()
            o = interp.get_tensor(out["index"])[0]
            probs = (o.astype(np.float32) - out_zp) * out_scale

            order = np.argsort(-probs)
            pred_idx = int(order[0])
            pred = LABELS[pred_idx]
            conf = float(probs[pred_idx])
            second = float(probs[order[1]])
            margin = conf - second

            # Margin gate — non-speech noise (cough, clap, breath > VAD) lands
            # in OOD region of the feature space, model splits its probability
            # between several classes. Real keywords concentrate >80% on one.
            margin_ok = margin >= args.margin
            conf_ok = conf >= args.threshold
            fire = margin_ok and conf_ok

            if not fire:
                if not margin_ok:
                    verdict = f"rejected (margin {margin*100:.0f}% < {args.margin*100:.0f}%; OOD?)"
                else:
                    verdict = "rejected (below threshold)"
            elif pred == "silence":
                verdict = "silence (no action)"
            else:
                verdict = f"FIRE -> {pred.upper()}"
            print(f"  predicted: {pred:8s} @ {conf*100:5.1f}%   margin={margin*100:4.1f}%   peak={peak:.3f}   => {verdict}")

            for i in order[:3]:
                bar = "#" * int(probs[i] * 30)
                print(f"     {LABELS[i]:8s}  {probs[i]*100:5.1f}%  {bar}")
            print()

    except KeyboardInterrupt:
        pass

    print("\nbye.")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model",         default=TFLITE_PATH)
    p.add_argument("--device",        type=int, default=None,
                   help="input device index (use --list-devices to see options)")
    p.add_argument("--duration",      type=float, default=3.0,
                   help="recording window in seconds (default 3.0). The model "
                        "still sees a 1.0s slice — we slide a 1s window over the "
                        "recording and pick the highest-energy segment, so you "
                        "can speak naturally without timing the keyword.")
    p.add_argument("--threshold",     type=float, default=0.50,
                   help="confidence threshold to count as a fire (default 0.50, "
                        "lower than firmware's 0.85 because clean mic input is "
                        "lower-confidence than augmented training data)")
    p.add_argument("--vad-peak",      type=float, default=0.10,
                   help="peak amplitude below which input is treated as silence "
                        "before invoking the model (default 0.10). Lower if your "
                        "mic gain is low.")
    p.add_argument("--margin",        type=float, default=0.30,
                   help="minimum gap between top-1 and top-2 confidence to "
                        "accept a prediction (default 0.30). Filters out OOD "
                        "noise (cough, clap, ambient bursts).")
    p.add_argument("--list-devices",  action="store_true",
                   help="list available input devices and exit")
    return p.parse_args()


if __name__ == "__main__":
    main(_parse_args())
