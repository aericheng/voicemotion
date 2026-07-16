/*
 * test_ptalk.c — unit tests for the Push-to-Talk state machine.
 * Contract: docs/06_firmware/SDD_VoiceMotion.md §5 transition table.
 */

#include "ptalk.h"
#include "unity.h"

static ptalk_t m;

void setUp(void)    { ptalk_init(&m); }
void tearDown(void) {}

/* ---------- init ---------- */

static void test_init_parks_in_idle(void) {
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

/* ---------- SDD §5 transitions, one per case ---------- */

static void test_idle_plus_sw1_pressed_goes_to_recording(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_RECORDING, ptalk_state(&m));
}

static void test_recording_plus_sw1_released_goes_to_processing(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    TEST_ASSERT_EQUAL_INT(PTALK_PROCESSING, ptalk_state(&m));
}

static void test_recording_plus_timeout_goes_to_processing(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_TIMEOUT);
    TEST_ASSERT_EQUAL_INT(PTALK_PROCESSING, ptalk_state(&m));
}

static void test_processing_plus_kws_accepted_goes_to_executing(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    TEST_ASSERT_EQUAL_INT(PTALK_EXECUTING, ptalk_state(&m));
}

static void test_processing_plus_kws_rejected_goes_to_idle(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    ptalk_on_event(&m, PTALK_EV_KWS_REJECTED);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

static void test_executing_plus_exec_done_goes_to_idle(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    ptalk_on_event(&m, PTALK_EV_EXEC_DONE);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

/* ---------- full happy-path roundtrip ---------- */

static void test_full_roundtrip_accepted(void) {
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE,       ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_RECORDING,  ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    TEST_ASSERT_EQUAL_INT(PTALK_PROCESSING, ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    TEST_ASSERT_EQUAL_INT(PTALK_EXECUTING,  ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_EXEC_DONE);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE,       ptalk_state(&m));
}

/* ---------- invalid events are silent no-ops ---------- */

static void test_idle_ignores_sw1_released(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

static void test_idle_ignores_kws_accepted(void) {
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

static void test_idle_ignores_exec_done(void) {
    ptalk_on_event(&m, PTALK_EV_EXEC_DONE);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

static void test_recording_ignores_sw1_pressed_again(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_RECORDING, ptalk_state(&m));
}

static void test_executing_ignores_sw1_events(void) {
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_EXECUTING, ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    TEST_ASSERT_EQUAL_INT(PTALK_EXECUTING, ptalk_state(&m));
}

/* ---------- NULL-safety (issue #39) ---------- */
/*
 * Contract: every other pure-logic module in src/controller/logic is
 * explicitly NULL-safe and tested. ptalk originally dereferenced `m` in
 * all three APIs, which made it (a) inconsistent with the rest of the
 * codebase and (b) a guaranteed Cortex-M4 hard fault if a future caller
 * (lazy init, optional PTT) ever passed NULL. These tests pin the
 * NULL-safety contract so a refactor dropping the guards trips CI.
 */

static void test_null_init_does_not_crash(void) {
    /* Before fix: segfault on `m->state = ...`. After fix: silent no-op. */
    ptalk_init(NULL);   /* no assertion needed — reaching next line = pass */
    TEST_PASS();
}

static void test_null_state_returns_safe_default(void) {
    /* Safe default is PTALK_IDLE — matches the "no activity / don't
     * execute" spirit of the runtime silence-veto elsewhere. */
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(NULL));
}

static void test_null_on_event_does_not_crash(void) {
    ptalk_on_event(NULL, PTALK_EV_SW1_PRESSED);
    ptalk_on_event(NULL, PTALK_EV_KWS_ACCEPTED);
    ptalk_on_event(NULL, PTALK_EV_EXEC_DONE);
    TEST_PASS();
}

static void test_null_calls_do_not_poison_later_valid_calls(void) {
    /* A NULL-safe guard that accidentally writes to a shared static
     * would pass the three "does not crash" tests above but silently
     * break subsequent valid calls. Assert no such leak:
     *   1. Init a valid instance (setUp() above already did).
     *   2. Fire NULL calls interspersed with valid ones.
     *   3. Verify the valid instance's state-machine transitions
     *      remain exactly what the non-NULL contract promises.
     */
    /* Baseline: setUp() left m in IDLE. */
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));

    /* Interleave a NULL init; shouldn't touch `m`. */
    ptalk_init(NULL);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));

    /* Fire a valid event → state transitions normally. */
    ptalk_on_event(&m, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_RECORDING, ptalk_state(&m));

    /* Interleave a NULL on_event; shouldn't affect `m`. */
    ptalk_on_event(NULL, PTALK_EV_SW1_PRESSED);
    TEST_ASSERT_EQUAL_INT(PTALK_RECORDING, ptalk_state(&m));

    /* Valid flow continues correctly through all four states. */
    ptalk_on_event(&m, PTALK_EV_SW1_RELEASED);
    TEST_ASSERT_EQUAL_INT(PTALK_PROCESSING, ptalk_state(&m));
    ptalk_on_event(NULL, PTALK_EV_KWS_ACCEPTED);    /* NULL mid-flow */
    ptalk_on_event(&m, PTALK_EV_KWS_ACCEPTED);
    TEST_ASSERT_EQUAL_INT(PTALK_EXECUTING, ptalk_state(&m));
    ptalk_on_event(&m, PTALK_EV_EXEC_DONE);
    TEST_ASSERT_EQUAL_INT(PTALK_IDLE, ptalk_state(&m));
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_init_parks_in_idle);
    RUN_TEST(test_idle_plus_sw1_pressed_goes_to_recording);
    RUN_TEST(test_recording_plus_sw1_released_goes_to_processing);
    RUN_TEST(test_recording_plus_timeout_goes_to_processing);
    RUN_TEST(test_processing_plus_kws_accepted_goes_to_executing);
    RUN_TEST(test_processing_plus_kws_rejected_goes_to_idle);
    RUN_TEST(test_executing_plus_exec_done_goes_to_idle);
    RUN_TEST(test_full_roundtrip_accepted);
    RUN_TEST(test_idle_ignores_sw1_released);
    RUN_TEST(test_idle_ignores_kws_accepted);
    RUN_TEST(test_idle_ignores_exec_done);
    RUN_TEST(test_recording_ignores_sw1_pressed_again);
    RUN_TEST(test_executing_ignores_sw1_events);
    RUN_TEST(test_null_init_does_not_crash);
    RUN_TEST(test_null_state_returns_safe_default);
    RUN_TEST(test_null_on_event_does_not_crash);
    RUN_TEST(test_null_calls_do_not_poison_later_valid_calls);
    return UNITY_END();
}
