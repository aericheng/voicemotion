/*
 * test_hand_control.c — unit tests for the pure-logic hand motion planner.
 * Contract: src/controller/logic/hand_control.h + docs/06_firmware/
 * SDD_VoiceMotion.md §6.5 + proposals/proposal_A_VoiceMotion.md §2.5.
 */

#include "hand_control.h"
#include "unity.h"
#include <stdint.h>
#include <string.h>

static finger_cmd_t plan[HAND_FINGER_COUNT];

void setUp(void) {
    memset(plan, 0x5A, sizeof(plan)); /* poison pattern */
}
void tearDown(void) {}

/* ---------- safety: unknown / silence / invalid enum ---------- */

static void test_unknown_label_returns_empty_plan(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, hand_control_plan(KWS_LABEL_UNKNOWN, plan));
}

static void test_silence_label_returns_empty_plan(void) {
    TEST_ASSERT_EQUAL_UINT8(0U, hand_control_plan(KWS_LABEL_SILENCE, plan));
}

static void test_out_of_range_label_is_safe(void) {
    /* enum value outside declared range must still be safe. */
    TEST_ASSERT_EQUAL_UINT8(0U, hand_control_plan((kws_label_t)42, plan));
    TEST_ASSERT_EQUAL_UINT8(0U, hand_control_plan((kws_label_t)255, plan));
}

static void test_demo_is_placeholder_no_motion(void) {
    /* DEMO sequence handled by separate module per hand_control.h doc. */
    TEST_ASSERT_EQUAL_UINT8(0U, hand_control_plan(KWS_LABEL_DEMO, plan));
}

/* ---------- GRASP: all five fingers close ---------- */

static void test_grasp_plans_five_commands(void) {
    TEST_ASSERT_EQUAL_UINT8(HAND_FINGER_COUNT, hand_control_plan(KWS_LABEL_GRASP, plan));
}

static void test_grasp_all_fingers_close(void) {
    hand_control_plan(KWS_LABEL_GRASP, plan);
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_EQUAL_INT(FINGER_DIR_CLOSE, plan[i].direction);
    }
}

static void test_grasp_motor_ids_cover_all_five(void) {
    uint8_t seen[HAND_FINGER_COUNT] = {0};
    hand_control_plan(KWS_LABEL_GRASP, plan);
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_TRUE(plan[i].motor_id < HAND_FINGER_COUNT);
        seen[plan[i].motor_id] = 1;
    }
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_EQUAL_UINT8(1U, seen[i]);
    }
}

/* ---------- RELEASE: all five fingers open ---------- */

static void test_release_all_fingers_open(void) {
    TEST_ASSERT_EQUAL_UINT8(HAND_FINGER_COUNT, hand_control_plan(KWS_LABEL_RELEASE, plan));
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_EQUAL_INT(FINGER_DIR_OPEN, plan[i].direction);
    }
}

/* ---------- POINT: index opens, the other four close ---------- */

static void test_point_plans_five_commands(void) {
    TEST_ASSERT_EQUAL_UINT8(HAND_FINGER_COUNT, hand_control_plan(KWS_LABEL_POINT, plan));
}

static void test_point_index_finger_opens(void) {
    hand_control_plan(KWS_LABEL_POINT, plan);
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        if (plan[i].motor_id == HAND_FINGER_INDEX) {
            TEST_ASSERT_EQUAL_INT(FINGER_DIR_OPEN, plan[i].direction);
            return;
        }
    }
    TEST_FAIL_MESSAGE("no command for index finger in POINT plan");
}

static void test_point_non_index_fingers_close(void) {
    hand_control_plan(KWS_LABEL_POINT, plan);
    uint8_t close_count = 0;
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        if (plan[i].motor_id != HAND_FINGER_INDEX) {
            TEST_ASSERT_EQUAL_INT(FINGER_DIR_CLOSE, plan[i].direction);
            close_count++;
        }
    }
    TEST_ASSERT_EQUAL_UINT8(HAND_FINGER_COUNT - 1U, close_count);
}

/* ---------- STOP: explicit zero-speed hold on every finger ---------- */

static void test_stop_plans_five_hold_commands(void) {
    TEST_ASSERT_EQUAL_UINT8(HAND_FINGER_COUNT, hand_control_plan(KWS_LABEL_STOP, plan));
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_EQUAL_INT(FINGER_DIR_HOLD, plan[i].direction);
        TEST_ASSERT_EQUAL_UINT8(0U, plan[i].duty_pct);
    }
}

/* ---------- bounds: duty ≤ 100, duration ≤ 3000 on any plan ---------- */

static void check_plan_bounds(kws_label_t label) {
    uint8_t n = hand_control_plan(label, plan);
    for (uint8_t i = 0; i < n; ++i) {
        TEST_ASSERT_TRUE_MESSAGE(plan[i].duty_pct     <= 100U,  "duty_pct exceeds 100");
        TEST_ASSERT_TRUE_MESSAGE(plan[i].duration_ms  <= 3000U, "duration exceeds 3000 ms");
        TEST_ASSERT_TRUE_MESSAGE(plan[i].motor_id     <  HAND_FINGER_COUNT, "motor_id oob");
    }
}

static void test_all_labels_respect_hard_bounds(void) {
    check_plan_bounds(KWS_LABEL_UNKNOWN);
    check_plan_bounds(KWS_LABEL_SILENCE);
    check_plan_bounds(KWS_LABEL_GRASP);
    check_plan_bounds(KWS_LABEL_RELEASE);
    check_plan_bounds(KWS_LABEL_POINT);
    check_plan_bounds(KWS_LABEL_STOP);
    check_plan_bounds(KWS_LABEL_DEMO);
}

static void test_grasp_uses_nonzero_duty_and_duration(void) {
    hand_control_plan(KWS_LABEL_GRASP, plan);
    for (uint8_t i = 0; i < HAND_FINGER_COUNT; ++i) {
        TEST_ASSERT_TRUE(plan[i].duty_pct    > 0U);
        TEST_ASSERT_TRUE(plan[i].duration_ms > 0U);
    }
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_unknown_label_returns_empty_plan);
    RUN_TEST(test_silence_label_returns_empty_plan);
    RUN_TEST(test_out_of_range_label_is_safe);
    RUN_TEST(test_demo_is_placeholder_no_motion);
    RUN_TEST(test_grasp_plans_five_commands);
    RUN_TEST(test_grasp_all_fingers_close);
    RUN_TEST(test_grasp_motor_ids_cover_all_five);
    RUN_TEST(test_release_all_fingers_open);
    RUN_TEST(test_point_plans_five_commands);
    RUN_TEST(test_point_index_finger_opens);
    RUN_TEST(test_point_non_index_fingers_close);
    RUN_TEST(test_stop_plans_five_hold_commands);
    RUN_TEST(test_all_labels_respect_hard_bounds);
    RUN_TEST(test_grasp_uses_nonzero_duty_and_duration);
    return UNITY_END();
}
