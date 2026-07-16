/*
 * test_finger_motion.c — unit tests for the PWM duty profile.
 * Contract: src/controller/logic/finger_motion.h header diagram.
 *
 * Profile parameters used across tests:
 *   duration_ms = 500    -> ramp boundary = 500 / 5 = 100
 *   duty_pct    = 80     -> plateau value
 *
 * Time axis with these parameters:
 *     t=0     duty=0    (ramp-up start)
 *     t=50    duty=40   (ramp-up midpoint, linear)
 *     t=100   duty=80   (plateau start; elapsed_ms == ramp_ms falls through to plateau)
 *     t=399   duty=80   (plateau, just before ramp-down)
 *     t=400   duty=80   (ramp-down start = duration-ramp)
 *     t=450   duty=40   (ramp-down midpoint)
 *     t=499   duty≈0    (ramp-down tail, integer division)
 *     t=500   duty=0    (done)
 *     t=1000  duty=0    (done, past duration)
 */

#include "finger_motion.h"
#include "unity.h"
#include <stdint.h>

void setUp(void)    {}
void tearDown(void) {}

/* Helper: build a CLOSE command with the standard trapezoid parameters. */
static finger_cmd_t std_close_cmd(void) {
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 80U, 500U };
    return c;
}

/* ---------- FINGER_DIR_HOLD: always zero drive ---------- */

static void test_hold_returns_zero_at_start(void) {
    finger_cmd_t c = { 2U, FINGER_DIR_HOLD, 100U, 500U };
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 0U));
}

static void test_hold_returns_zero_mid(void) {
    finger_cmd_t c = { 2U, FINGER_DIR_HOLD, 100U, 500U };
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 250U));
}

static void test_hold_ignores_duty_pct(void) {
    /* Even if a future planner sets duty_pct > 0 on a HOLD command by
     * mistake, finger_motion must not drive the motor. */
    finger_cmd_t c = { 2U, FINGER_DIR_HOLD, 80U, 500U };
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 50U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 400U));
}

/* ---------- CLOSE ramp-up ---------- */

static void test_close_at_t0_is_zero(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(std_close_cmd(), 0U));
}

static void test_close_ramp_up_midpoint_is_half_duty(void) {
    /* t=50 inside ramp_ms=100, linear: 80 * 50 / 100 = 40 */
    TEST_ASSERT_EQUAL_UINT8(40U, finger_motion_sample_duty(std_close_cmd(), 50U));
}

static void test_close_at_ramp_boundary_enters_plateau(void) {
    /* t=100 boundary — spec: ramp-up covers [0, ramp_ms); at ramp_ms the
     * plateau starts. Returns full duty. */
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(std_close_cmd(), 100U));
}

/* ---------- CLOSE plateau ---------- */

static void test_close_plateau_mid_is_full_duty(void) {
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(std_close_cmd(), 250U));
}

static void test_close_plateau_just_before_rampdown_is_full_duty(void) {
    /* t=399 is still in plateau (ramp-down starts at duration-ramp=400). */
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(std_close_cmd(), 399U));
}

/* ---------- CLOSE ramp-down ---------- */

static void test_close_ramp_down_start_is_full_duty(void) {
    /* t=400 = duration-ramp, ramp-down starts → still duty. */
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(std_close_cmd(), 400U));
}

static void test_close_ramp_down_midpoint_is_half_duty(void) {
    /* t=450, down_ms = 500-450 = 50. 80*50/100 = 40. */
    TEST_ASSERT_EQUAL_UINT8(40U, finger_motion_sample_duty(std_close_cmd(), 450U));
}

static void test_close_at_duration_is_zero(void) {
    /* t == duration means command done → 0. */
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(std_close_cmd(), 500U));
}

static void test_close_past_duration_stays_zero(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(std_close_cmd(), 1000U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(std_close_cmd(), UINT32_MAX));
}

/* ---------- OPEN is symmetric with CLOSE ---------- */

static void test_open_has_same_magnitude_profile_as_close(void) {
    finger_cmd_t close = { 0U, FINGER_DIR_CLOSE, 80U, 500U };
    finger_cmd_t open  = { 0U, FINGER_DIR_OPEN,  80U, 500U };
    for (uint32_t t = 0U; t <= 600U; t += 50U) {
        TEST_ASSERT_EQUAL_UINT8_MESSAGE(
            finger_motion_sample_duty(close, t),
            finger_motion_sample_duty(open, t),
            "open / close must produce the same magnitude profile");
    }
}

/* ---------- Degenerate inputs ---------- */

static void test_zero_duration_returns_zero(void) {
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 80U, 0U };
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 0U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 1U));
}

static void test_zero_duty_returns_zero(void) {
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 0U, 500U };
    for (uint32_t t = 0U; t < 500U; t += 50U) {
        TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, t));
    }
}

static void test_out_of_range_direction_is_safe(void) {
    /* Defensive: enum value outside declared range must not drive motor. */
    finger_cmd_t c = { 0U, (finger_dir_t)99, 80U, 500U };
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 100U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 250U));
}

static void test_duty_pct_above_100_is_clamped(void) {
    /* A future planner bug that writes 200 into duty_pct must not
     * produce >100 PWM output. */
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 200U, 500U };
    uint8_t d = finger_motion_sample_duty(c, 250U);
    TEST_ASSERT_TRUE_MESSAGE(d <= 100U, "duty must be clamped to 100");
}

/* ---------- finger_motion_is_done ---------- */

static void test_is_done_false_at_start(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_is_done(std_close_cmd(), 0U));
}

static void test_is_done_false_during_plateau(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_is_done(std_close_cmd(), 250U));
}

static void test_is_done_true_at_duration(void) {
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(std_close_cmd(), 500U));
}

static void test_is_done_true_past_duration(void) {
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(std_close_cmd(), 9999U));
}

static void test_is_done_true_for_zero_duration(void) {
    /* STOP plan emits HOLD + duration=0 — should be immediately done. */
    finger_cmd_t c = { 0U, FINGER_DIR_HOLD, 0U, 0U };
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 0U));
}

static void test_is_done_true_for_hold_with_nonzero_duration(void) {
    /* HOLD is a lock directive, not a timed action — done regardless of
     * whether the caller invented a non-zero duration. Regression guard
     * for the header contract (rule: HOLD → is_done = 1). */
    finger_cmd_t c = { 0U, FINGER_DIR_HOLD, 0U, 500U };
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 0U));
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 250U));
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 9999U));
}

static void test_is_done_true_for_zero_duty_close(void) {
    /* A CLOSE command with duty_pct == 0 is a degenerate no-op in
     * sample_duty() (returns 0 for the entire duration). Without a
     * matching is_done() short-circuit, the PTT state machine would
     * stay in EXECUTING for the full duration_ms (up to 65 s) while
     * zero PWM was emitted — observable to a tester as "button
     * pressed, nothing moved, UI frozen for many seconds". This test
     * guards the parity rule both directions. */
    finger_cmd_t c_close = { 0U, FINGER_DIR_CLOSE, 0U, 500U };
    finger_cmd_t c_open  = { 0U, FINGER_DIR_OPEN,  0U, 500U };
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c_close, 0U));
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c_close, 250U));
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c_open,  0U));
    /* And sample_duty() really does return 0 for these — pair both
     * rules in one test so a future change dropping either pops loudly. */
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c_close, 0U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c_close, 250U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c_open,  0U));
}

static void test_is_done_true_for_out_of_range_direction(void) {
    /* An enum value outside CLOSE/OPEN/HOLD (e.g. via uninitialised
     * memory or a future enum addition that the state-machine glue
     * hasn't been taught yet) must complete immediately — sample_duty()
     * already returns 0 for these, so waiting out duration_ms in
     * EXECUTING would just wedge the PTT state machine for up to 65 s
     * with no motion. Defensive parity with sample_duty()'s rule. */
    finger_cmd_t c = { 0U, (finger_dir_t)99, 80U, 500U };
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 0U));
    TEST_ASSERT_EQUAL_UINT8(1U, finger_motion_is_done(c, 9999U));
    /* And sample_duty really does return 0 for the same input — pair
     * the two rules in one test so a future change that drops one will
     * pop loudly here. */
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 0U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_sample_duty(c, 250U));
}

/* ---------- Tiny duration (ramp_ms == 0) — explicit rectangular ---------- */

static void test_tiny_duration_degenerates_to_rectangular(void) {
    /* duration = 3 ms → ramp_ms = 3 / 5 = 0. Profile collapses to
     * "full duty for 0..duration-1, zero at duration". No ramp. */
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 80U, 3U };
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(c, 0U));
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(c, 1U));
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_sample_duty(c, 2U));
    TEST_ASSERT_EQUAL_UINT8( 0U, finger_motion_sample_duty(c, 3U));   /* done */
}

static void test_duration_1_is_safe(void) {
    /* Smallest non-zero duration → ramp_ms = 0. Single tick of full
     * duty then done. */
    finger_cmd_t c = { 0U, FINGER_DIR_OPEN, 50U, 1U };
    TEST_ASSERT_EQUAL_UINT8(50U, finger_motion_sample_duty(c, 0U));
    TEST_ASSERT_EQUAL_UINT8( 0U, finger_motion_sample_duty(c, 1U));
}

/* ---------- Largest representable duration boundary (UINT16_MAX) ---------- */

static void test_max_duration_linear_math_is_sane(void) {
    /* finger_cmd_t.duration_ms is uint16_t, so UINT16_MAX = 65535 ms is
     * the largest *representable* field value. The planner contract in
     * hand_control.h bounds duration_ms to 0..3000 for single-shot plans,
     * so this test exercises the low-level ramp arithmetic *outside* the
     * planner's guaranteed range — a robustness check, not a statement
     * that a 65 s finger command is intentional. Pick mid-ramp and verify
     * linearity: ramp_ms = 65535 / 5 = 13107, elapsed = ramp/2 = 6553,
     * expected duty = 100 × 6553 / 13107 ≈ 49.99 → integer 49. */
    finger_cmd_t c = { 0U, FINGER_DIR_CLOSE, 100U, 65535U };
    const uint32_t ramp_ms  = 65535U / 5U;
    const uint32_t elapsed  = ramp_ms / 2U;
    uint8_t got = finger_motion_sample_duty(c, elapsed);
    TEST_ASSERT_TRUE_MESSAGE(got >= 49U && got <= 50U,
                             "mid-ramp at UINT16_MAX duration should be ~50");
}

/* ===================================================================== *
 *  finger_motion_to_pwm_duty — position-mode mapping
 * ===================================================================== */

static void test_to_pwm_duty_hold_returns_zero(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty(FINGER_DIR_HOLD, 80U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty(FINGER_DIR_HOLD, 0U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty(FINGER_DIR_HOLD, 100U));
}

static void test_to_pwm_duty_zero_magnitude_returns_zero(void) {
    /* zero magnitude = "no drive at this instant" = SOFTSTOP, regardless
     * of direction. Critical: would-be CLOSE @ mag=0 must NOT emit 12 %
     * (that would keep slave in RUN at TargetPos=0 instead of releasing). */
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty(FINGER_DIR_CLOSE, 0U));
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty(FINGER_DIR_OPEN,  0U));
}

static void test_to_pwm_duty_close_endpoints(void) {
    /* mag=1 → 12 + 1×83/100 = 12.83 → 12 (integer truncate, just at
     * slave's P_PWM_START so RUN engages). */
    TEST_ASSERT_EQUAL_UINT8(12U, finger_motion_to_pwm_duty(FINGER_DIR_CLOSE, 1U));
    /* mag=100 → 12 + 83 = 95 (slave P_PWM_MAX = encoder=32767). */
    TEST_ASSERT_EQUAL_UINT8(95U, finger_motion_to_pwm_duty(FINGER_DIR_CLOSE, 100U));
}

static void test_to_pwm_duty_open_inverts_close(void) {
    /* OPEN @ mag=100 should equal CLOSE @ mag=0 conceptually (one
     * extreme of finger travel) — but mag=0 is SOFTSTOP, so we compare
     * OPEN @ mag=100 against the explicit value 12 instead.
     * mag=100, OPEN → 95 - 83 = 12. */
    TEST_ASSERT_EQUAL_UINT8(12U, finger_motion_to_pwm_duty(FINGER_DIR_OPEN, 100U));
    /* mag=1, OPEN → 95 - 0 = 95 (~just-curled finger, opposite extreme). */
    TEST_ASSERT_EQUAL_UINT8(95U, finger_motion_to_pwm_duty(FINGER_DIR_OPEN, 1U));
}

static void test_to_pwm_duty_close_midpoint(void) {
    /* mag=50 → 12 + 50×83/100 = 12 + 41 = 53. Symmetry: OPEN @ 50 = 95-41 = 54. */
    TEST_ASSERT_EQUAL_UINT8(53U, finger_motion_to_pwm_duty(FINGER_DIR_CLOSE, 50U));
    TEST_ASSERT_EQUAL_UINT8(54U, finger_motion_to_pwm_duty(FINGER_DIR_OPEN,  50U));
}

static void test_to_pwm_duty_clamps_above_100(void) {
    /* Mirror sample_duty's clamp behaviour. */
    TEST_ASSERT_EQUAL_UINT8(95U, finger_motion_to_pwm_duty(FINGER_DIR_CLOSE, 200U));
    TEST_ASSERT_EQUAL_UINT8(12U, finger_motion_to_pwm_duty(FINGER_DIR_OPEN,  200U));
}

static void test_to_pwm_duty_unknown_direction_safe(void) {
    /* Defensive parity with sample_duty: unknown enum → 0 (no drive). */
    TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_to_pwm_duty((finger_dir_t)42, 80U));
}

/* ===================================================================== *
 *  finger_motion_apply_home_offset — per-finger compensation
 * ===================================================================== */

static void test_apply_home_offset_zero_passthrough(void) {
    /* SOFTSTOP must never be perturbed by the home offset (would make
     * slave enter RUN unintentionally). */
    for (uint8_t i = 0U; i < 5U; ++i) {
        TEST_ASSERT_EQUAL_UINT8(0U, finger_motion_apply_home_offset(i, 0U));
    }
}

static void test_apply_home_offset_default_table_is_identity(void) {
    /* Default offsets are all 0 — every finger passes base_duty through
     * unchanged. Tuning happens by editing the table in finger_motion.c. */
    TEST_ASSERT_EQUAL_UINT8(53U, finger_motion_apply_home_offset(0U, 53U));
    TEST_ASSERT_EQUAL_UINT8(80U, finger_motion_apply_home_offset(4U, 80U));
}

static void test_apply_home_offset_clamps_to_active_range(void) {
    /* base_duty=12 (just at P_PWM_START) with default offset 0 → 12.
     * If a future tuner sets a -5 offset, the clamp should hold it at
     * FINGER_PWM_MIN_PCT=12 not 7 (which would be SOFTSTOP territory).
     * Same idea on the high side: 95 + 10 must clamp to 95. We can't
     * test this without modifying the table at compile time, so
     * exercise the clamp by hitting the boundaries with default 0:    */
    TEST_ASSERT_EQUAL_UINT8(FINGER_PWM_MIN_PCT,
                            finger_motion_apply_home_offset(0U, FINGER_PWM_MIN_PCT));
    TEST_ASSERT_EQUAL_UINT8(FINGER_PWM_MAX_PCT,
                            finger_motion_apply_home_offset(0U, FINGER_PWM_MAX_PCT));
}

static void test_apply_home_offset_out_of_range_id_passthrough(void) {
    /* Defensive: bogus finger_id returns base unchanged rather than
     * sampling random memory or crashing. */
    TEST_ASSERT_EQUAL_UINT8(53U, finger_motion_apply_home_offset(9U, 53U));
    TEST_ASSERT_EQUAL_UINT8(53U, finger_motion_apply_home_offset(255U, 53U));
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_hold_returns_zero_at_start);
    RUN_TEST(test_hold_returns_zero_mid);
    RUN_TEST(test_hold_ignores_duty_pct);
    RUN_TEST(test_close_at_t0_is_zero);
    RUN_TEST(test_close_ramp_up_midpoint_is_half_duty);
    RUN_TEST(test_close_at_ramp_boundary_enters_plateau);
    RUN_TEST(test_close_plateau_mid_is_full_duty);
    RUN_TEST(test_close_plateau_just_before_rampdown_is_full_duty);
    RUN_TEST(test_close_ramp_down_start_is_full_duty);
    RUN_TEST(test_close_ramp_down_midpoint_is_half_duty);
    RUN_TEST(test_close_at_duration_is_zero);
    RUN_TEST(test_close_past_duration_stays_zero);
    RUN_TEST(test_open_has_same_magnitude_profile_as_close);
    RUN_TEST(test_zero_duration_returns_zero);
    RUN_TEST(test_zero_duty_returns_zero);
    RUN_TEST(test_out_of_range_direction_is_safe);
    RUN_TEST(test_duty_pct_above_100_is_clamped);
    RUN_TEST(test_is_done_false_at_start);
    RUN_TEST(test_is_done_false_during_plateau);
    RUN_TEST(test_is_done_true_at_duration);
    RUN_TEST(test_is_done_true_past_duration);
    RUN_TEST(test_is_done_true_for_zero_duration);
    RUN_TEST(test_is_done_true_for_hold_with_nonzero_duration);
    RUN_TEST(test_is_done_true_for_zero_duty_close);
    RUN_TEST(test_is_done_true_for_out_of_range_direction);
    RUN_TEST(test_tiny_duration_degenerates_to_rectangular);
    RUN_TEST(test_duration_1_is_safe);
    RUN_TEST(test_max_duration_linear_math_is_sane);
    /* Position-mode translation + home-offset (DEMO1 slave path). */
    RUN_TEST(test_to_pwm_duty_hold_returns_zero);
    RUN_TEST(test_to_pwm_duty_zero_magnitude_returns_zero);
    RUN_TEST(test_to_pwm_duty_close_endpoints);
    RUN_TEST(test_to_pwm_duty_open_inverts_close);
    RUN_TEST(test_to_pwm_duty_close_midpoint);
    RUN_TEST(test_to_pwm_duty_clamps_above_100);
    RUN_TEST(test_to_pwm_duty_unknown_direction_safe);
    RUN_TEST(test_apply_home_offset_zero_passthrough);
    RUN_TEST(test_apply_home_offset_default_table_is_identity);
    RUN_TEST(test_apply_home_offset_clamps_to_active_range);
    RUN_TEST(test_apply_home_offset_out_of_range_id_passthrough);
    return UNITY_END();
}
