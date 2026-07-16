/*
 * test_energy_accum.c — unit tests for the motor-run-time accumulator.
 * Contract: src/controller/logic/energy_accum.h and
 * proposals/proposal_A_VoiceMotion.md §3.4.
 */

#include "energy_accum.h"
#include "unity.h"
#include <stdint.h>

static energy_accum_t e;

void setUp(void)    { energy_accum_init(&e); }
void tearDown(void) {}

/* ---------- init ---------- */

static void test_init_zeroes_all_counters(void) {
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_run_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_command_count(&e));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_saved_ws(&e));
}

/* ---------- wall vs run-time accounting ---------- */

static void test_tick_with_zero_active_counts_wall_only(void) {
    energy_accum_tick(&e, 100U, 0U);
    TEST_ASSERT_EQUAL_UINT32(100U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(0U,   energy_accum_run_ms(&e));
}

static void test_tick_with_active_motors_counts_both(void) {
    energy_accum_tick(&e, 50U, 3U);
    TEST_ASSERT_EQUAL_UINT32(50U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(50U, energy_accum_run_ms(&e));
}

static void test_run_ms_only_counts_ticks_with_any_active(void) {
    /* 1 s idle + 0.5 s running + 0.3 s idle = 1.8 s wall, 0.5 s run. */
    energy_accum_tick(&e, 1000U, 0U);
    energy_accum_tick(&e, 500U, 2U);
    energy_accum_tick(&e, 300U, 0U);
    TEST_ASSERT_EQUAL_UINT32(1800U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(500U,  energy_accum_run_ms(&e));
}

static void test_active_count_does_not_scale_run_time(void) {
    /* 1 motor active for 100 ms == 5 motors active for 100 ms in terms
     * of RUN TIME (not energy). The saved-W·s computation is based on
     * wall - run; per-motor energy is not this module's concern. */
    energy_accum_tick(&e, 100U, 1U);
    TEST_ASSERT_EQUAL_UINT32(100U, energy_accum_run_ms(&e));

    energy_accum_init(&e);
    energy_accum_tick(&e, 100U, 5U);
    TEST_ASSERT_EQUAL_UINT32(100U, energy_accum_run_ms(&e));
}

static void test_dt_zero_is_a_no_op(void) {
    energy_accum_tick(&e, 0U, 5U);
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_run_ms(&e));
}

/* ---------- command counter ---------- */

static void test_record_command_increments_counter(void) {
    energy_accum_record_command(&e);
    energy_accum_record_command(&e);
    energy_accum_record_command(&e);
    TEST_ASSERT_EQUAL_UINT32(3U, energy_accum_command_count(&e));
}

static void test_record_command_independent_of_tick(void) {
    /* Commands and ticks are orthogonal. A command recorded with no
     * prior tick is still counted. */
    energy_accum_record_command(&e);
    TEST_ASSERT_EQUAL_UINT32(1U, energy_accum_command_count(&e));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_wall_ms(&e));
}

/* ---------- saved-energy computation ---------- */

static void test_saved_ws_is_zero_when_always_running(void) {
    /* Motors always on → no saving vs always-on baseline. */
    energy_accum_tick(&e, 10000U, 3U);
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_saved_ws(&e));
}

static void test_saved_ws_matches_idle_seconds_times_baseline(void) {
    /* Scenario: 10 s wall with motors off, then 2 s wall with motors on.
     * Totals: wall = 12 s, run = 2 s, idle = wall - run = 10 s.
     * Baseline = 5 × 7.32 W = 36.6 W. Expected saved = 10 × 36.6 = 366 W·s.
     * Integer math with ENERGY_BASELINE_MW = 36600 mW:
     *     10000 ms × 36600 mW / 1_000_000 = 366 */
    energy_accum_tick(&e, 10000U, 0U);
    energy_accum_tick(&e,  2000U, 3U);

    TEST_ASSERT_EQUAL_UINT32(12000U, energy_accum_wall_ms(&e));
    TEST_ASSERT_EQUAL_UINT32( 2000U, energy_accum_run_ms(&e));
    TEST_ASSERT_EQUAL_UINT32(  366U, energy_accum_saved_ws(&e));
}

/* White-box defensive test: direct field manipulation sets wall < run,
 * which normal tick sequences cannot produce. Catches regressions where
 * an over-eager optimiser removes the guard in saved_ws. */
static void test_saved_ws_handles_wall_less_than_run_defensively(void) {
    energy_accum_t corrupt = { .wall_ms = 100U, .motor_run_ms = 200U,
                               .command_count = 0U };
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_saved_ws(&corrupt));
}

static void test_saved_ws_after_fresh_init_is_zero(void) {
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_saved_ws(&e));
}

static void test_saved_ws_uses_full_32bit_arithmetic_at_long_idle(void) {
    /* 1 hour = 3600 s of pure idle → 3600 × 36.6 = 131 760 W·s.
     * Plain uint32 intermediate (ms × mW = 3.6e6 × 3.66e4 = 1.3e11)
     * overflows uint32_t → implementation must promote to uint64. */
    energy_accum_tick(&e, 3600U * 1000U, 0U);
    TEST_ASSERT_EQUAL_UINT32(131760U, energy_accum_saved_ws(&e));
}

/* ---------- NULL safety ---------- */

static void test_all_apis_null_safe(void) {
    /* None of these should dereference NULL. */
    energy_accum_init(NULL);
    energy_accum_tick(NULL, 100U, 5U);
    energy_accum_record_command(NULL);
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_wall_ms(NULL));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_run_ms(NULL));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_command_count(NULL));
    TEST_ASSERT_EQUAL_UINT32(0U, energy_accum_saved_ws(NULL));
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_init_zeroes_all_counters);
    RUN_TEST(test_tick_with_zero_active_counts_wall_only);
    RUN_TEST(test_tick_with_active_motors_counts_both);
    RUN_TEST(test_run_ms_only_counts_ticks_with_any_active);
    RUN_TEST(test_active_count_does_not_scale_run_time);
    RUN_TEST(test_dt_zero_is_a_no_op);
    RUN_TEST(test_record_command_increments_counter);
    RUN_TEST(test_record_command_independent_of_tick);
    RUN_TEST(test_saved_ws_is_zero_when_always_running);
    RUN_TEST(test_saved_ws_matches_idle_seconds_times_baseline);
    RUN_TEST(test_saved_ws_handles_wall_less_than_run_defensively);
    RUN_TEST(test_saved_ws_after_fresh_init_is_zero);
    RUN_TEST(test_saved_ws_uses_full_32bit_arithmetic_at_long_idle);
    RUN_TEST(test_all_apis_null_safe);
    return UNITY_END();
}
