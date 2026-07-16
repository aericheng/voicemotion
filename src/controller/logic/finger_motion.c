/*
 * finger_motion.c — PWM duty profile over a finger_cmd_t lifetime.
 * Contract: finger_motion.h header diagram.
 */

#include "finger_motion.h"

uint8_t finger_motion_sample_duty(finger_cmd_t cmd, uint32_t elapsed_ms) {
    /* HOLD: no active drive regardless of other fields. */
    if (cmd.direction == FINGER_DIR_HOLD) {
        return 0U;
    }
    /* Defensive: any enum value outside CLOSE/OPEN is treated as HOLD. */
    if (cmd.direction != FINGER_DIR_CLOSE && cmd.direction != FINGER_DIR_OPEN) {
        return 0U;
    }
    /* Degenerate inputs → no motion. */
    if (cmd.duty_pct == 0U || cmd.duration_ms == 0U) {
        return 0U;
    }
    /* Command finished. */
    if (elapsed_ms >= cmd.duration_ms) {
        return 0U;
    }

    const uint8_t  duty    = (cmd.duty_pct > 100U) ? 100U : cmd.duty_pct;
    const uint32_t ramp_ms = cmd.duration_ms / 5U;   /* 20 % ramp each side */

    /* Tiny duration (1..4 ms) collapses ramp_ms to 0. Rather than relying
     * on the ramp-up / ramp-down branches to silently miss their predicate,
     * handle the case explicitly: the command degenerates to a rectangular
     * pulse at full duty. This also guarantees no downstream division by
     * zero can ever occur, regardless of refactor. */
    if (ramp_ms == 0U) {
        return duty;
    }

    if (elapsed_ms < ramp_ms) {
        /* Ramp-up: 0 → duty linearly over ramp_ms. Promote to uint64 for
         * the product to cover absurd elapsed_ms inputs without overflow
         * (100 × UINT32_MAX exceeds UINT32_MAX). */
        return (uint8_t)(((uint64_t)duty * (uint64_t)elapsed_ms) / ramp_ms);
    }
    if (elapsed_ms >= cmd.duration_ms - ramp_ms) {
        /* Ramp-down: duty → 0 linearly over the final ramp_ms. */
        const uint32_t down_ms = cmd.duration_ms - elapsed_ms;
        return (uint8_t)(((uint64_t)duty * (uint64_t)down_ms) / ramp_ms);
    }
    /* Plateau. */
    return duty;
}

/* -------------------------------------------------------------------- *
 *  Position-mode translation + home-offset compensation
 *  See finger_motion.h for the full contract.
 * -------------------------------------------------------------------- */

/* Per-finger home-offset table. Signed whole-percent shifts applied
 * AFTER finger_motion_to_pwm_duty() and BEFORE pwm_motor_set_duty().
 *
 * Tuning workflow (no slave reflash needed):
 *   1. Boot master + 5 slaves, run a known gesture (e.g. GRASP).
 *   2. Visually compare the 5 fingers' final positions.
 *   3. For each finger that's curled less than the others, ADD positive
 *      offset (e.g. +5). For one curled more, SUBTRACT (e.g. -5).
 *   4. Rebuild + reflash master only. Repeat from step 1 until aligned.
 *
 * Rough scale: 1 % PWM ≈ 32767 / 83 ≈ 395 encoder counts ≈ ~2° at the
 * motor shaft (1:125 gearbox makes this ~0.016° at the finger). For a
 * useful visual correction expect to need ±2..±10. Leave values you
 * haven't tuned at 0 — clamp inside apply_home_offset() prevents
 * accidental SOFTSTOP from a wide-but-untuned shift.
 *
 * Indexed by HAND_FINGER_THUMB / INDEX / MIDDLE / RING / PINKY (0..4)
 * — see hand_control.h. */
static const int8_t finger_motion_home_offset_pct[5] = {
    /* THUMB  */  0,
    /* INDEX  */  0,
    /* MIDDLE */  0,
    /* RING   */  0,
    /* PINKY  */  0,
};

uint8_t finger_motion_to_pwm_duty(finger_dir_t dir, uint8_t magnitude_pct) {
    /* SOFTSTOP cases — slave PID releases, finger goes limp. */
    if (dir == FINGER_DIR_HOLD) {
        return 0U;
    }
    if (magnitude_pct == 0U) {
        return 0U;
    }

    const uint8_t mag = (magnitude_pct > 100U) ? 100U : magnitude_pct;
    /* Range of "active" PWM that maps to encoder 0..MAX in the slave. */
    const uint32_t span = (uint32_t)(FINGER_PWM_MAX_PCT - FINGER_PWM_MIN_PCT); /* 83 */

    if (dir == FINGER_DIR_CLOSE) {
        /* mag=1 → 12 + 0 ≈ 12 (just above START, near encoder 0)
         * mag=100 → 12 + 83 = 95 (encoder MAX). */
        return (uint8_t)(FINGER_PWM_MIN_PCT + ((uint32_t)mag * span) / 100U);
    }
    if (dir == FINGER_DIR_OPEN) {
        /* Inverted mapping: high magnitude → low duty (toward encoder 0). */
        return (uint8_t)(FINGER_PWM_MAX_PCT - ((uint32_t)mag * span) / 100U);
    }
    /* Unknown direction — defensive SOFTSTOP, mirrors sample_duty()'s
     * behaviour for out-of-range enum values. */
    return 0U;
}

uint8_t finger_motion_apply_home_offset(uint8_t finger_id, uint8_t base_duty) {
    /* Don't perturb a deliberate SOFTSTOP. */
    if (base_duty == 0U) {
        return 0U;
    }
    /* Out-of-range id passes through unchanged — caller is responsible
     * for staying within HAND_FINGER_COUNT, but mis-indexing should fail
     * silently rather than crash a finger to a random offset. */
    if (finger_id >= 5U) {
        return base_duty;
    }

    int16_t adjusted = (int16_t)base_duty + finger_motion_home_offset_pct[finger_id];
    if (adjusted < (int16_t)FINGER_PWM_MIN_PCT) {
        adjusted = (int16_t)FINGER_PWM_MIN_PCT;
    }
    if (adjusted > (int16_t)FINGER_PWM_MAX_PCT) {
        adjusted = (int16_t)FINGER_PWM_MAX_PCT;
    }
    return (uint8_t)adjusted;
}

uint8_t finger_motion_is_done(finger_cmd_t cmd, uint32_t elapsed_ms) {
    /* HOLD is a "lock current position" directive, not a timed action —
     * treat it as completed immediately so the PTT state machine can
     * leave EXECUTING without waiting. Non-HOLD commands complete when
     * the command's own duration has elapsed (which is already 0 for
     * a 0-duration command → also immediately done).
     *
     * Out-of-range direction values are treated as HOLD for the same
     * reason sample_duty() treats them that way: the driver won't emit
     * any motion for an unknown direction, so waiting out duration_ms
     * in EXECUTING would wedge the state machine for up to 65 s. Fail
     * fast → finish the (no-op) command and return to IDLE.
     *
     * CLOSE/OPEN commands with zero duty_pct are also degenerate no-ops
     * in sample_duty() (always returns 0). The planner normally never
     * emits such a command, but a future planner bug or a field-specific
     * override that zeroes duty could otherwise wedge the state machine
     * for the full duration_ms while no PWM is produced. Treat them as
     * immediately done too, to keep is_done() semantics aligned with
     * "no drive emitted → nothing to wait for". duration_ms == 0 was
     * already covered by the elapsed >= duration check, but listing it
     * explicitly here makes the degenerate-no-op contract self-contained
     * and unambiguous. */
    if (cmd.direction != FINGER_DIR_CLOSE && cmd.direction != FINGER_DIR_OPEN) {
        return 1U;
    }
    if (cmd.duty_pct == 0U || cmd.duration_ms == 0U) {
        return 1U;
    }
    return (elapsed_ms >= cmd.duration_ms) ? 1U : 0U;
}
