"""Deterministic MFCC golden references for the VoiceMotion KWS pipeline.

Locks the local Python MFCC implementation (src/ml/voicemotion_kws/mfcc.py)
to specific numerical outputs on a fixed set of synthetic signals. Any
change to the pipeline shows up as an .npy diff in
tests/python/fixtures/goldens/, which the tests/python/test_mfcc_golden
suite catches as a numerical regression.

The same goldens serve as bit-equivalence references for the firmware C
port (M3, src/controller/ai/mfcc.c) — the C output must match these within
an agreed tolerance.

NOTE: This is a fresh scaffold against KWS v0.2 (25 ms / 400-sample frames,
512-FFT, 40 MFCC, librosa-backed, CMVN-on). It is NOT the cmsisdsp-backed
[49,10] golden that arete-sleep-404/makentu-2026-panjit @ 090f7c8 carried
under the same path — that golden encoded an ARM Hello-Edge regime
(40 ms / 1024-FFT / 10 MFCC / no CMVN) which the local KWS v0.2 model
does not match. Importing it would silently mis-train any C port that
trusted it.
"""
