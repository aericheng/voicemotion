/*
 * confidence.c — KWS softmax output → accept/reject decision.
 * Contract: confidence.h + ADR-002 + ADR-004 + SDD §6.3.
 */

#include "confidence.h"

kws_decision_t confidence_decide(const uint8_t probs[KWS_MODEL_CLASS_COUNT]) {
    kws_decision_t d = { KWS_LABEL_UNKNOWN, 0U, 0U };

    if (probs == NULL) {
        return d;
    }

    /* argmax with strict `>` so ties break toward the lower index
     * (deterministic, matches test_tie_prefers_lower_class_index). */
    size_t  argmax = 0U;
    uint8_t maxp   = probs[0];
    for (size_t i = 1U; i < KWS_MODEL_CLASS_COUNT; ++i) {
        if (probs[i] > maxp) {
            maxp   = probs[i];
            argmax = i;
        }
    }

    /* Always report the argmax probability for LCD / log display, even
     * on rejected decisions. */
    d.confidence_q8 = maxp;

    /* Silence-class veto: if the model's top class is "no speech", the
     * user didn't issue a command — decline to execute regardless of
     * confidence magnitude. */
    if (argmax == KWS_IDX_SILENCE) {
        return d;
    }

    /* Strict `>` threshold: exactly 217 is rejected. */
    if (maxp <= KWS_CONFIDENCE_THRESHOLD_Q8) {
        return d;
    }

    /* KWS_IDX_* is intentionally aligned with kws_label_t values
     * (SDD §6.3), so argmax maps directly. */
    d.label    = (kws_label_t)argmax;
    d.accepted = 1U;
    return d;
}

kws_decision_t confidence_from_int8_softmax(const int8_t raw[KWS_MODEL_CLASS_COUNT]) {
    if (raw == NULL) {
        kws_decision_t d = { KWS_LABEL_UNKNOWN, 0U, 0U };
        return d;
    }

    /* Standard TFLite int8 softmax: zero_point = -128. Adding 128 maps
     * [-128, 127] directly onto [0, 255] uint8 Q8. `raw[i] + 128` is
     * computed in int (after integer promotion), always within [0, 255],
     * so the uint8_t cast cannot overflow. */
    uint8_t scaled[KWS_MODEL_CLASS_COUNT];
    for (size_t i = 0U; i < KWS_MODEL_CLASS_COUNT; ++i) {
        scaled[i] = (uint8_t)(raw[i] + 128);
    }
    return confidence_decide(scaled);
}
