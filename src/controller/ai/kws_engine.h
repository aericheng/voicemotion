/*
 * kws_engine.h — Glue layer for the on-device KWS pipeline.
 *
 * Orchestrates the M2 audio output -> M3 inference -> Phase 4 decision
 * chain into a single call:
 *
 *     int16_t pcm[16000];
 *     audio_capture_get_last_second(pcm);
 *     kws_decision_t d = kws_engine_process(pcm);
 *     if (d.accepted) { drive_motor(d.label); }
 *
 * Internal pipeline (each step's owning module / docs):
 *
 *   int16 PCM
 *     -> mfcc_compute_i16   (src/controller/ai/mfcc.{c,h}, SDD §6.2)
 *           -> float32 [40][49] CMVN'd MFCC
 *     -> tflm_invoke        (src/controller/ai/tflm_wrapper.{cc,h})
 *           -> int8 [6] raw softmax
 *     -> confidence_from_int8_softmax  (src/controller/logic/confidence.{c,h},
 *                                       imported in Phase 4)
 *           -> kws_decision_t {label, confidence_q8, accepted}
 *
 * This header intentionally returns the same `kws_decision_t` that
 * `confidence.h` defines — the engine is a thin orchestration layer
 * that adds NO new decision logic. Threshold tuning, silence veto,
 * tie-break: all live in `confidence.c`. If you find yourself adding
 * an `if (label == ...)` here, push it down to confidence.c first.
 *
 * Pure C, no hardware includes — host-testable from tests/ in the
 * limited sense that the glue path can be exercised against mocked
 * mfcc/tflm. The actual MFCC + TFLM execution requires the firmware
 * link, so end-to-end correctness is verified on-target (Phase 8).
 */
#ifndef KWS_ENGINE_H
#define KWS_ENGINE_H

#include <stdint.h>

#include "hand_control.h"   /* kws_label_t — drags confidence's enum */
#include "confidence.h"     /* kws_decision_t */

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    KWS_ENGINE_OK              = 0,
    KWS_ENGINE_ERR_TFLM_INIT   = 1,    /* tflm_init failed; caller should
                                          surface this — engine is unusable */
    KWS_ENGINE_ERR_NULL_PCM    = 2,    /* kws_engine_process passed NULL  */
    KWS_ENGINE_ERR_INVOKE      = 3,    /* tflm_invoke returned non-OK     */
} kws_engine_status_t;

/* Initialise the KWS subsystem. Calls mfcc_init() (precomputes mel +
 * DCT tables) and tflm_init() (parses model, allocates tensors in CCM
 * arena). Idempotent — safe to call again, the underlying inits are
 * each idempotent.
 *
 * Returns KWS_ENGINE_OK on success, KWS_ENGINE_ERR_TFLM_INIT if the
 * TFLM AllocateTensors path failed (most commonly: arena too small,
 * or a missing op registration in tflm_wrapper.cc).
 *
 * Must be called once after boot, before the first
 * kws_engine_process(). Calling kws_engine_process() before init
 * returns a default UNKNOWN decision.                                  */
kws_engine_status_t kws_engine_init(void);

/* Run one inference pass on a 1-second 16 kHz int16 PCM buffer.
 *
 * @param pcm_in  pointer to MFCC_N_SAMPLES (16000) int16 mono PCM
 *                samples. The buffer is read once, contents not
 *                retained. Caller owns it.
 *
 * Returns the decision per `confidence_from_int8_softmax()` —
 * `{label, confidence_q8, accepted}`. On any internal error
 * (NULL pcm, tflm_invoke failure, etc.) returns a safe default
 * `{KWS_LABEL_UNKNOWN, 0, 0}` so the PTT state machine treats it as
 * "no command".                                                        */
kws_decision_t kws_engine_process(const int16_t *pcm_in);

/* Diagnostic: the last-error code from kws_engine_process(). Cleared
 * to KWS_ENGINE_OK on each call that succeeds; sticks until the next
 * successful call otherwise. Useful for surfacing why a recent
 * decision was UNKNOWN — separates "model said silence" from "TFLM
 * failed".                                                             */
kws_engine_status_t kws_engine_last_error(void);

#ifdef __cplusplus
}
#endif
#endif  /* KWS_ENGINE_H */
