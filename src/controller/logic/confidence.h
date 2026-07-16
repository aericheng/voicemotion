/*
 * confidence.h — KWS softmax output → accept/reject decision.
 *
 * Bridges the DS-CNN int8 inference output to the PTT state machine:
 * feeds `PTALK_EV_KWS_ACCEPTED` / `PTALK_EV_KWS_REJECTED` events.
 *
 * Contract per docs/06_firmware/ADR.md §ADR-002 and §ADR-004, and
 * class-index ordering per docs/06_firmware/SDD_VoiceMotion.md §6.3:
 *   - Confidence threshold = 0.92 (scaled Q8 = 235 / 255) — v0.11 optimum
 *   - Silence-class veto: if argmax is silence, decision is UNKNOWN
 *     even at high confidence (user didn't speak a command)
 *   - Tie-break: on equal probabilities, the lower class index wins
 *
 * The KWS_IDX_* constants match the kws_label_t enum values one-to-one
 * by design, so argmax can be cast directly to kws_label_t. Do NOT
 * reorder KWS_IDX_* or kws_label_t without also updating SDD §6.3 and
 * the training-pipeline preprocessing config that produces the softmax
 * axis in this order.
 *
 * Pure C, no hardware includes — host-testable from tests/.
 */

#ifndef VM_CONFIDENCE_H
#define VM_CONFIDENCE_H

#include "hand_control.h"   /* kws_label_t */
#include <stddef.h>
#include <stdint.h>

/* Model output class indices — identical to kws_label_t values for the
 * six classes the model actually emits (UNKNOWN is a runtime decision,
 * not a model class, so it has no KWS_IDX_* constant). */
#define KWS_MODEL_CLASS_COUNT     6U
#define KWS_IDX_GRASP             0U    /* == KWS_LABEL_GRASP */
#define KWS_IDX_RELEASE           1U    /* == KWS_LABEL_RELEASE */
#define KWS_IDX_POINT             2U    /* == KWS_LABEL_POINT */
#define KWS_IDX_STOP              3U    /* == KWS_LABEL_STOP */
#define KWS_IDX_DEMO              4U    /* == KWS_LABEL_DEMO */
#define KWS_IDX_SILENCE           5U    /* == KWS_LABEL_SILENCE */

/* v0.11 (2026-05-09): bumped 217 → 235 after fine-grained threshold sweep
 * on the v0.11 model (venue-trained + 4 mislabels fixed).  At 0.92
 * (=ceil(0.92*255)=235) ff_holdout drops to 20% (vs 40% at any threshold
 * ≤ 0.90) with only -2% recall (88.2% → 86.3%).  v0.11 calibration differs
 * from v0.10 (where 0.88/Q8=225 was optimal) — re-sweep on every retrain.
 *
 * Strict greater-than semantics in confidence.c: conf > threshold = accepted. */
#define KWS_CONFIDENCE_THRESHOLD_Q8   235U

typedef struct {
    kws_label_t  label;           /* KWS_LABEL_* mapped from argmax index,
                                     or KWS_LABEL_UNKNOWN if rejected */
    uint8_t      confidence_q8;   /* max(probs), 0..255 */
    uint8_t      accepted;        /* 1 if the PTT state machine should
                                     move to EXECUTING; 0 otherwise */
} kws_decision_t;

/*
 * Reduce a 6-class quantised softmax vector to a single decision.
 *
 * If `probs == NULL`, returns {UNKNOWN, 0, 0} (safe default).
 *
 * Decision logic:
 *   1. argmax -> class_idx with the largest probability, ties broken by
 *      lowest index.
 *   2. If class_idx == KWS_IDX_SILENCE -> label = UNKNOWN, accepted = 0.
 *   3. Else if probs[class_idx] <= threshold -> label = UNKNOWN,
 *      accepted = 0.
 *   4. Else -> label = (kws_label_t)argmax, accepted = 1.
 *
 * In all cases, confidence_q8 in the return is the argmax probability
 * (useful for LCD / log display even on rejected decisions).
 */
kws_decision_t confidence_decide(const uint8_t probs[KWS_MODEL_CLASS_COUNT]);

/*
 * Convenience wrapper for the **standard TFLite int8 softmax quantization**
 * (zero_point = -128, scale = 1/256, which is what TFLM emits for a softmax
 * output when the converter is called with the default
 * `inference_output_type = tf.int8`). Converts raw int8 values in
 * [-128, 127] to uint8 Q8 values in [0, 255] by adding 128, then calls
 * confidence_decide() on the result.
 *
 * Callers should prefer this function when feeding TFLM output directly —
 * it removes the integration-time sign / zero-point trap that bit us once
 * already (int8 -1 reinterpreted as uint8 255 → spurious silence veto).
 *
 * If the model uses a NON-standard quantization (custom zero_point or
 * scale ≠ 1/256), do NOT use this wrapper. Convert the int8 output to
 * uint8 Q8 yourself with the right dequantize → requantize math and call
 * confidence_decide() directly.
 *
 * Verify your quantization by dumping the model's tensor metadata:
 *     python -c "import tflite; ... m.get_tensor(out_idx).quantization"
 * Expected for "standard": zero_point=-128, scale close to 0.00390625.
 *
 * NULL-safe: if `raw == NULL`, returns {UNKNOWN, 0, 0} without dereferencing.
 */
kws_decision_t confidence_from_int8_softmax(const int8_t raw[KWS_MODEL_CLASS_COUNT]);

#endif /* VM_CONFIDENCE_H */
