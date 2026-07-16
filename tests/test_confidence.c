/*
 * test_confidence.c — unit tests for the KWS softmax decision logic.
 * Contract: src/controller/logic/confidence.h.
 *
 * Class-index layout (matches SDD §6.3 + confidence.h KWS_IDX_*):
 *   probs[0] = GRASP
 *   probs[1] = RELEASE
 *   probs[2] = POINT
 *   probs[3] = STOP
 *   probs[4] = DEMO
 *   probs[5] = SILENCE
 *
 * The threshold (0.92 in real numbers, 235 on the 0..255 scale; v0.11
 * empirical optimum) is tested at both sides of the boundary to lock
 * the strict-greater-than semantics. Silence-class veto and NULL-probs
 * safety are exercised explicitly since they are safety-critical for
 * the on-demo path.
 */

#include "confidence.h"
#include "unity.h"
#include <stdint.h>
#include <string.h>

void setUp(void)    {}
void tearDown(void) {}

/* ---------- NULL safety ---------- */

static void test_null_probs_returns_safe_unknown(void) {
    kws_decision_t d = confidence_decide(NULL);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(0U, d.confidence_q8);
}

/* ---------- Argmax + label mapping (clear winners) ---------- */

static void test_clear_grasp_is_accepted(void) {
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 250U, 0U, 0U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(250U, d.confidence_q8);
}

static void test_clear_release_is_accepted(void) {
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 240U, 0U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_RELEASE, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

static void test_clear_point_is_accepted(void) {
    /* 245 > 235 threshold (v0.11 optimum). Originally 230 under v0.8 0.85. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 0U, 245U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_POINT, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

static void test_clear_stop_is_accepted(void) {
    /* 245 > 235 threshold (v0.11 optimum). Originally 220 under v0.8 0.85. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 0U, 0U, 245U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_STOP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

static void test_clear_demo_is_accepted(void) {
    /* 240 > 235 threshold (v0.11 optimum). Originally 218 under v0.8 0.85. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 0U, 0U, 0U, 240U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_DEMO, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

/* ---------- Silence-class veto ---------- */

static void test_high_confidence_silence_is_unknown_not_accepted(void) {
    /* Model is very sure the user said nothing — decline to execute
     * even though the argmax probability is well above threshold. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 0U, 0U, 0U, 0U, 255U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    /* confidence_q8 still reports the argmax prob for LCD display. */
    TEST_ASSERT_EQUAL_UINT8(255U, d.confidence_q8);
}

static void test_all_zero_probs_is_unknown(void) {
    /* All ties → lowest index (grasp) wins tie-break. maxp = 0 fails the
     * threshold check → UNKNOWN via sub-threshold path, not via silence
     * veto. Same outcome as the old UNKNOWN-first enum order. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 0U, 0U, 0U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
}

/* ---------- Threshold boundary (strict > 235) ---------- */

static void test_exactly_threshold_is_rejected(void) {
    /* conf == threshold is NOT accepted; strict > required. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { KWS_CONFIDENCE_THRESHOLD_Q8, 0U, 0U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(KWS_CONFIDENCE_THRESHOLD_Q8, d.confidence_q8);
}

static void test_one_above_threshold_is_accepted(void) {
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = {
        (uint8_t)(KWS_CONFIDENCE_THRESHOLD_Q8 + 1U), 0U, 0U, 0U, 0U, 0U
    };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

static void test_one_below_threshold_is_rejected(void) {
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = {
        (uint8_t)(KWS_CONFIDENCE_THRESHOLD_Q8 - 1U), 0U, 0U, 0U, 0U, 0U
    };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
}

/* ---------- Tie-break policy (lower index wins) ---------- */

static void test_tie_prefers_lower_class_index(void) {
    /* grasp and release both 240 → grasp (index 0) wins over release (1).
     * Bumped 230 → 240 alongside threshold raise to v0.11's Q8 235; old 230
     * would be sub-threshold rejected first, masking the tie-break under test. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 240U, 240U, 0U, 0U, 0U, 0U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

static void test_silence_strictly_greater_triggers_veto(void) {
    /* In the SDD §6.3 layout, silence is index 5 — the HIGHEST index —
     * so it never wins a tie. Veto only triggers when silence is
     * strictly greater than every command. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 200U, 0U, 0U, 0U, 0U, 255U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(255U, d.confidence_q8);
}

static void test_silence_tied_with_grasp_does_not_veto(void) {
    /* Regression for the index-ordering change: silence and grasp both
     * at 255 → grasp (index 0) wins the tie, silence veto does NOT fire,
     * command is accepted. Documents the new ordering's behaviour. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 255U, 0U, 0U, 0U, 0U, 255U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

/* ---------- Adversarial: noisy near-threshold ---------- */

static void test_almost_even_split_with_tiny_argmax_margin(void) {
    /* All classes have mid-range probs, grasp (index 0) just barely on
     * top. Below threshold → unknown. */
    const uint8_t probs[KWS_MODEL_CLASS_COUNT] = { 180U, 170U, 175U, 160U, 165U, 100U };
    kws_decision_t d = confidence_decide(probs);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    /* But the argmax prob should still be reported for LCD. */
    TEST_ASSERT_EQUAL_UINT8(180U, d.confidence_q8);
}

/* ---------- confidence_from_int8_softmax (TFLM bridge) ---------- */

static void test_from_int8_null_raw_returns_unknown(void) {
    kws_decision_t d = confidence_from_int8_softmax(NULL);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(0U, d.confidence_q8);
}

static void test_from_int8_max_grasp_is_accepted(void) {
    /* int8 127 = "probability ≈ 1" in the standard softmax quantization.
     * After +128 offset: scaled = 255 → clearly above threshold, argmax
     * is GRASP. This is the prototypical "model very sure you said grasp"
     * integration case. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { 127, -128, -128, -128, -128, -128 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(255U, d.confidence_q8);
}

static void test_from_int8_max_silence_triggers_veto(void) {
    /* int8 127 on the silence class (index 5) → scaled 255 on probs[5]
     * → silence argmax → veto → UNKNOWN. Regression for the original
     * int8-vs-uint8 sign trap that motivated this helper: without the
     * +128 offset, a `-1` (near zero probability) would be reinterpreted
     * as uint8 255 and fire a SPURIOUS veto. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { -128, -128, -128, -128, -128, 127 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(255U, d.confidence_q8);
}

static void test_from_int8_zero_maps_to_midpoint(void) {
    /* int8 0 maps to uint8 128 (midpoint). All ties → grasp wins
     * tie-break, but 128 <= 235 threshold → UNKNOWN via sub-threshold. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { 0, 0, 0, 0, 0, 0 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(128U, d.confidence_q8);
}

static void test_from_int8_exactly_threshold_is_rejected(void) {
    /* int8 107 → scaled 235 = threshold. Strict `>` means rejected. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { 107, -128, -128, -128, -128, -128 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_UNKNOWN, d.label);
    TEST_ASSERT_EQUAL_UINT8(0U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(KWS_CONFIDENCE_THRESHOLD_Q8, d.confidence_q8);
}

static void test_from_int8_one_above_threshold_is_accepted(void) {
    /* int8 108 → scaled 236 > threshold → accepted, label GRASP. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { 108, -128, -128, -128, -128, -128 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_GRASP, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
    TEST_ASSERT_EQUAL_UINT8(236U, d.confidence_q8);
}

static void test_from_int8_sign_conversion_is_correct(void) {
    /* Spot-check each raw→scaled mapping at three offsets so a future
     * refactor that accidentally drops the +128 offset (or uses cast
     * instead of arithmetic) cannot silently break the bridge. */
    const int8_t raw[KWS_MODEL_CLASS_COUNT] = { -128, -1, 0, 1, 127, -64 };
    kws_decision_t d = confidence_from_int8_softmax(raw);
    /* argmax is index 4 (int8 127 → 255). */
    TEST_ASSERT_EQUAL_UINT8(255U, d.confidence_q8);
    /* index 4 maps to KWS_LABEL_DEMO in SDD §6.3 order. */
    TEST_ASSERT_EQUAL_INT(KWS_LABEL_DEMO, d.label);
    TEST_ASSERT_EQUAL_UINT8(1U, d.accepted);
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_null_probs_returns_safe_unknown);
    RUN_TEST(test_clear_grasp_is_accepted);
    RUN_TEST(test_clear_release_is_accepted);
    RUN_TEST(test_clear_point_is_accepted);
    RUN_TEST(test_clear_stop_is_accepted);
    RUN_TEST(test_clear_demo_is_accepted);
    RUN_TEST(test_high_confidence_silence_is_unknown_not_accepted);
    RUN_TEST(test_all_zero_probs_is_unknown);
    RUN_TEST(test_exactly_threshold_is_rejected);
    RUN_TEST(test_one_above_threshold_is_accepted);
    RUN_TEST(test_one_below_threshold_is_rejected);
    RUN_TEST(test_tie_prefers_lower_class_index);
    RUN_TEST(test_silence_strictly_greater_triggers_veto);
    RUN_TEST(test_silence_tied_with_grasp_does_not_veto);
    RUN_TEST(test_almost_even_split_with_tiny_argmax_margin);
    RUN_TEST(test_from_int8_null_raw_returns_unknown);
    RUN_TEST(test_from_int8_max_grasp_is_accepted);
    RUN_TEST(test_from_int8_max_silence_triggers_veto);
    RUN_TEST(test_from_int8_zero_maps_to_midpoint);
    RUN_TEST(test_from_int8_exactly_threshold_is_rejected);
    RUN_TEST(test_from_int8_one_above_threshold_is_accepted);
    RUN_TEST(test_from_int8_sign_conversion_is_correct);
    return UNITY_END();
}
