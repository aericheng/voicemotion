/*
 * hand_control.h — pure-logic KWS-label → 5-finger motion planner.
 *
 * Contract: docs/06_firmware/SDD_VoiceMotion.md §6.5 + proposal_A §2.5.
 *
 * SDD §6.5's finger_cmd_t uses unsigned target_duty (0..100) only, which
 * cannot distinguish GRASP (close) from RELEASE (open). This header
 * extends the struct with an explicit finger_dir_t enum so the planner
 * layer stays independent of whatever PWM-duty convention the downstream
 * pwm_motor driver picks (split-around-50%, separate direction GPIO,
 * H-bridge polarity, etc.). The driver translates finger_dir_t + duty_pct
 * into a single PM30225V PWM-capture command at the hardware boundary.
 *
 * Pure C, no hardware includes — host-testable from tests/.
 */

#ifndef VM_HAND_CONTROL_H
#define VM_HAND_CONTROL_H

#include <stddef.h>
#include <stdint.h>

#define HAND_FINGER_COUNT     5U

/* Finger-index convention, thumb-first left-to-right on a right hand. */
#define HAND_FINGER_THUMB     0U
#define HAND_FINGER_INDEX     1U
#define HAND_FINGER_MIDDLE    2U
#define HAND_FINGER_RING      3U
#define HAND_FINGER_PINKY     4U

/* Safe magnitude for PWM duty in single-command plans (leaves 20 % head-
 * room from full scale). The planner exposes this so tests reference it
 * symbolically instead of hard-coding 80 in multiple places. */
#define HAND_DEFAULT_DUTY_PCT     80U
#define HAND_DEFAULT_DURATION_MS  500U

/* Explicit values pin this enum to docs/06_firmware/SDD_VoiceMotion.md §6.3.
 * The order matches the DS-CNN softmax output axis that the KWS training
 * pipeline produces — class index EQUALS enum value. Do NOT reorder
 * without also updating §6.3 and the training preprocessing config. */
typedef enum {
    KWS_LABEL_GRASP   = 0,
    KWS_LABEL_RELEASE = 1,
    KWS_LABEL_POINT   = 2,
    KWS_LABEL_STOP    = 3,
    KWS_LABEL_DEMO    = 4,
    KWS_LABEL_SILENCE = 5,   /* model class "silence" */
    KWS_LABEL_UNKNOWN = 6,   /* sub-threshold confidence or decode error */
} kws_label_t;

typedef enum {
    FINGER_DIR_HOLD  = 0,    /* zero-speed lock, ignore duty_pct */
    FINGER_DIR_CLOSE = 1,    /* flex, toward fist */
    FINGER_DIR_OPEN  = 2,    /* extend, toward flat palm */
} finger_dir_t;

typedef struct {
    uint8_t       motor_id;      /* 0..HAND_FINGER_COUNT-1 */
    finger_dir_t  direction;
    uint8_t       duty_pct;      /* 0..100 magnitude; ignored when HOLD */
    uint16_t      duration_ms;   /* 0..3000 */
} finger_cmd_t;

/*
 * Fill out_plan (capacity >= HAND_FINGER_COUNT) with the motion plan for
 * `label`. Returns the number of finger_cmd_t actually written (0..5).
 *
 * Safety contract (what this planner actually guarantees):
 *   - UNKNOWN / SILENCE / any out-of-range enum value -> returns 0, no motion
 *   - motor_id is always within 0..HAND_FINGER_COUNT-1
 *   - duty_pct values written come from named constants below
 *     (HAND_DEFAULT_DUTY_PCT = 80 or 0), always within 0..100
 *   - duration_ms values come from HAND_DEFAULT_DURATION_MS (500) or 0,
 *     always within 0..3000
 *   - future planners that introduce dynamic duty/duration MUST add
 *     clamping at the point of assignment; this API does NOT clamp on
 *     behalf of its callers
 *
 * DEMO is currently a no-op placeholder (returns 0) — the gesture
 * sequence is outside the planner's single-shot contract and will be
 * provided by a future `hand_sequence` module driven by a tick counter.
 */
uint8_t hand_control_plan(kws_label_t label, finger_cmd_t out_plan[HAND_FINGER_COUNT]);

#endif /* VM_HAND_CONTROL_H */
