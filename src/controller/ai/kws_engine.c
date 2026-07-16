/*
 * kws_engine.c — Thin glue between MFCC, TFLM, and the Phase 4
 *                confidence-decision logic.
 *
 * See kws_engine.h for the contract. This file holds NO new decision
 * logic — every interesting threshold / veto / tie-break lives in
 * confidence.c. If a future tweak feels like it belongs here, it
 * almost certainly belongs there instead.
 */

#include "kws_engine.h"

#include "mfcc.h"
#include "tflm_wrapper.h"
#include "confidence.h"

/* Per-call MFCC scratch. ~7.84 KB BSS (MFCC_N_MFCC * MFCC_N_FRAMES *
 * sizeof(float) = 40 * 49 * 4). Static because we don't want this on
 * the stack — main-thread budget is 8 KB (SDD §4) and mfcc_compute_i16
 * itself uses ~5 KB of that, so a stack-resident features matrix would
 * push us over.
 *
 * NOT thread-safe. The PTT state machine (SDD §5) only invokes
 * kws_engine_process() from the main thread post-RECORDING -> single
 * caller suffices.                                                     */
static mfcc_features_t s_features;

static int s_initialised = 0;

static kws_engine_status_t s_last_error = KWS_ENGINE_OK;


/* ─── Public API ──────────────────────────────────────────────────── */

kws_engine_status_t kws_engine_init(void) {
    /* mfcc_init is idempotent and returns void — can't fail in any
     * meaningful sense (it just precomputes tables). */
    mfcc_init();

    /* tflm_init may legitimately fail (arena too small, op resolver
     * missing an op, model schema mismatch). Don't latch s_initialised
     * if it does so subsequent kws_engine_process() calls also error
     * out cleanly rather than walking a half-initialised interpreter. */
    if (tflm_init() != TFLM_OK) {
        s_last_error = KWS_ENGINE_ERR_TFLM_INIT;
        return KWS_ENGINE_ERR_TFLM_INIT;
    }

    s_initialised = 1;
    s_last_error  = KWS_ENGINE_OK;
    return KWS_ENGINE_OK;
}

kws_decision_t kws_engine_process(const int16_t *pcm_in) {
    /* Default-return on any error so the PTT state machine never sees
     * an undefined kws_decision_t. confidence.c uses the same shape;
     * we mirror it here for callers that want a hard "no command"
     * signal regardless of why the pipeline didn't reach a verdict. */
    kws_decision_t fallback = { KWS_LABEL_UNKNOWN, 0U, 0U };

    if (!s_initialised) {
        /* tflm_init already failed and recorded the reason; preserve
         * that in s_last_error so the caller can ask. Don't overwrite
         * with NOT_INIT — KWS_ENGINE_ERR_TFLM_INIT is more useful. */
        return fallback;
    }
    if (pcm_in == NULL) {
        s_last_error = KWS_ENGINE_ERR_NULL_PCM;
        return fallback;
    }

    /* Step 1: MFCC. Folds the int16 -> float32 [-1, +1] scaling into
     * the per-sample read inside the framing loop, no 64 KB float
     * intermediate. */
    mfcc_compute_i16(pcm_in, s_features);

    /* Step 2: TFLM int8 inference. Wrapper handles per-call quantise
     * (float MFCC -> int8 with model-baked scale/zp) internally. */
    int8_t softmax[6];   /* TFLM_KWS_N_CLASSES */
    if (tflm_invoke(s_features, softmax) != TFLM_OK) {
        s_last_error = KWS_ENGINE_ERR_INVOKE;
        return fallback;
    }

    /* Step 3: int8 softmax -> kws_decision_t. confidence.c handles
     * the int8 -> uint8 Q8 reinterpret (zp = -128 -> +0 offset),
     * silence-class veto, and 0.92 threshold (v0.11 optimum). */
    s_last_error = KWS_ENGINE_OK;
    return confidence_from_int8_softmax(softmax);
}

kws_engine_status_t kws_engine_last_error(void) {
    return s_last_error;
}
