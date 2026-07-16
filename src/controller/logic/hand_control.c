/*
 * hand_control.c — pure-logic KWS-label → 5-finger motion planner.
 * Contract: hand_control.h + docs/06_firmware/SDD_VoiceMotion.md §6.5.
 */

#include "hand_control.h"

static void fill_uniform(finger_cmd_t out[HAND_FINGER_COUNT],
                         finger_dir_t dir,
                         uint8_t  duty_pct,
                         uint16_t duration_ms) {
    for (uint8_t i = 0U; i < HAND_FINGER_COUNT; ++i) {
        out[i].motor_id    = i;
        out[i].direction   = dir;
        out[i].duty_pct    = duty_pct;
        out[i].duration_ms = duration_ms;
    }
}

uint8_t hand_control_plan(kws_label_t label, finger_cmd_t out_plan[HAND_FINGER_COUNT]) {
    switch (label) {
    case KWS_LABEL_GRASP:
        fill_uniform(out_plan, FINGER_DIR_CLOSE,
                     HAND_DEFAULT_DUTY_PCT, HAND_DEFAULT_DURATION_MS);
        return HAND_FINGER_COUNT;

    case KWS_LABEL_RELEASE:
        fill_uniform(out_plan, FINGER_DIR_OPEN,
                     HAND_DEFAULT_DUTY_PCT, HAND_DEFAULT_DURATION_MS);
        return HAND_FINGER_COUNT;

    case KWS_LABEL_POINT:
        for (uint8_t i = 0U; i < HAND_FINGER_COUNT; ++i) {
            out_plan[i].motor_id    = i;
            out_plan[i].direction   = (i == HAND_FINGER_INDEX)
                                      ? FINGER_DIR_OPEN
                                      : FINGER_DIR_CLOSE;
            out_plan[i].duty_pct    = HAND_DEFAULT_DUTY_PCT;
            out_plan[i].duration_ms = HAND_DEFAULT_DURATION_MS;
        }
        return HAND_FINGER_COUNT;

    case KWS_LABEL_STOP:
        fill_uniform(out_plan, FINGER_DIR_HOLD, 0U, 0U);
        return HAND_FINGER_COUNT;

    case KWS_LABEL_UNKNOWN:
    case KWS_LABEL_SILENCE:
    case KWS_LABEL_DEMO: /* sequence handled by future hand_sequence module */
    default:
        return 0U;
    }
}
