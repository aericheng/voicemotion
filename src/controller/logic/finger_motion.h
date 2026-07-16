/*
 * finger_motion.h — PWM duty profile over the lifetime of one finger_cmd_t.
 *
 * Downstream of hand_control. Given a finger_cmd_t (from hand_control_plan)
 * and elapsed time since the command started, returns the current PWM duty
 * magnitude the pwm_motor driver should push to the PM30225V's PWM-capture
 * input (see ADR-003).
 *
 * Direction (finger_dir_t) is handled separately by the driver — this
 * module only shapes the magnitude profile.
 *
 * Profile (trapezoidal linear ramp, fixed 20 % / 60 % / 20 % split):
 *
 *     duty
 *      ^
 *   D  |        _______________
 *      |       /               \
 *      |      /                 \
 *      |     /                   \
 *    0 +----+----+-----------+---+-------> elapsed_ms
 *      0    r    d-r         d
 *
 *   r = duration_ms / 5  (20 % ramp on each side)
 *   d = duration_ms
 *   D = duty_pct
 *
 * Design decisions:
 *   - Linear ramp picked for simplicity and predictability; can be
 *     swapped for s-curve later without API change.
 *   - FINGER_DIR_HOLD always returns 0 duty AND is_done = 1 — "hold
 *     current position" means no drive (the motor's own current loop
 *     holds position; we don't need to send PWM) AND the PTT state
 *     machine can leave EXECUTING immediately. If we later find a
 *     finger needs active hold torque, revisit here.
 *   - duration_ms == 0 returns 0 duty + is_done = 1 (immediate
 *     completion, no motion).
 *   - Tiny duration (1..4 ms) where ramp_ms = duration/5 = 0 degenerates
 *     to a rectangular pulse at full duty — explicit in the code so no
 *     division by zero is possible under any refactor.
 *   - elapsed_ms >= duration_ms returns 0 (command finished).
 *   - duty_pct is clamped to 0..100 defensively.
 *   - hand_control / the planner normally bounds cmd.duration_ms to
 *     0..3000 ms (see hand_control.h planner contract). Ramp math still
 *     uses a uint64 intermediate as defense-in-depth: given the current
 *     storage type finger_cmd_t.duration_ms = uint16_t (representable
 *     range 0..65535 ms) and the elapsed < duration early-return, uint32
 *     would already be safe even at the full uint16 range — but the cast
 *     costs nothing and protects against future field widening or a
 *     downstream caller that bypasses the planner's 0..3000 guarantee.
 *
 * Pure C, no hardware includes, no time source (elapsed is a parameter).
 * Host-testable from tests/.
 */

#ifndef VM_FINGER_MOTION_H
#define VM_FINGER_MOTION_H

#include "hand_control.h"   /* finger_cmd_t, finger_dir_t */
#include <stdint.h>

/*
 * Returns the PWM duty magnitude (0..100) at `elapsed_ms` into `cmd`.
 * See the profile diagram in the file header.
 */
uint8_t finger_motion_sample_duty(finger_cmd_t cmd, uint32_t elapsed_ms);

/*
 * Returns 1 once the command has completed, 0 otherwise. Used by the
 * PTT state-machine glue to decide when to emit PTALK_EV_EXEC_DONE.
 * Completion rules — all cases where sample_duty() would return 0 for
 * the entire command lifetime are also treated as immediately done:
 *   - FINGER_DIR_HOLD          → 1 immediately.
 *   - Out-of-range direction   → 1 immediately (defensive HOLD parity,
 *                                so an unknown direction can't wedge the
 *                                state machine in EXECUTING for up to 65 s).
 *   - CLOSE/OPEN, duty_pct = 0 → 1 immediately (no drive will ever be
 *                                emitted; waiting duration_ms is pointless
 *                                and could wedge the state machine if a
 *                                planner bug zeroed duty).
 *   - duration_ms = 0          → 1 immediately (explicit guard; also
 *                                covered by the CLOSE/OPEN timed path
 *                                since elapsed >= 0 is always true).
 *   - CLOSE/OPEN, other        → 1 when elapsed_ms >= duration_ms.
 */
uint8_t finger_motion_is_done(finger_cmd_t cmd, uint32_t elapsed_ms);

/* ===================================================================== *
 *  Position-mode translation layer (DEMO1 slave firmware, 2026-05-09)
 * ===================================================================== *
 *
 * The PM30225V slaves run modified DEMO1 voltage-mode source where the
 * input PWM duty maps to an absolute encoder position target via the
 * vendor's Trapezoidal_Planning. See memory/project_demo1_position_path.md.
 *
 * Slave's user_app_sub.h pins these duty thresholds (units = 0.1 %):
 *   P_PWM_STOP  = 100   →  duty < 10.0 %  → SOFTSTOP (PID releases)
 *   P_PWM_START = 120   →  duty ≥ 12.0 %  → enters RUN, TargetPos = 0
 *   P_PWM_MAX   = 950   →  duty 95.0 %    → TargetPos = P_POS_MAX = 32767
 *
 * So the live PWM duty range Master should output is **12–95 %**.
 * Anything outside collapses to one of the slave's two limits. Hence
 * finger_motion_to_pwm_duty() never emits a duty in (0, 12) — it would
 * be silently treated as SOFTSTOP and the gesture stops mid-flight.
 */

/* Duty boundaries (whole-percent) that map to slave's RUN range. Match
 * P_PWM_START / P_PWM_MAX in the slave's APP/H/user_app_sub.h. If the
 * teammate ever retunes those, update here in lockstep — AND update
 * PWM_MOTOR_SLAVE_MAX_PCT in `bsp/pwm_motor.h` to match (the BSP layer
 * has its own belt-and-braces clamp that mirrors this ceiling). */
#define FINGER_PWM_MIN_PCT     12U
#define FINGER_PWM_MAX_PCT     95U

/*
 * Translate (direction, magnitude) into the actual PWM duty the Master
 * should emit. Position-mode semantics: high duty = encoder near MAX,
 * low duty (but ≥ FINGER_PWM_MIN_PCT) = encoder near 0.
 *
 *   magnitude_pct == 0 (or HOLD) → returns 0 (SOFTSTOP / PID release).
 *   FINGER_DIR_CLOSE, mag in 1..100 → 12 + (mag × 83 / 100), range 12..95.
 *   FINGER_DIR_OPEN,  mag in 1..100 → 95 - (mag × 83 / 100), range 12..95.
 *
 * "CLOSE = high duty / OPEN = low duty" assumes tendon routing where
 * encoder count 0 corresponds to extended finger. If the team's hand
 * is wired the other way (encoder MAX = extended), flip the two cases
 * inside this function — the kws_demo / hand_control layer doesn't
 * need to know.
 *
 * Pure C, host-testable.
 */
uint8_t finger_motion_to_pwm_duty(finger_dir_t dir, uint8_t magnitude_pct);

/*
 * Per-finger home-offset compensation. Each MA600 magnetic encoder is
 * hand-glued to its motor shaft at slightly different rotational angles,
 * so encoder count 0 corresponds to a different physical finger angle
 * on each motor. Applying the same PWM duty therefore puts each finger
 * at a slightly different mechanical position.
 *
 * This function shifts a finger's PWM duty by a per-motor offset table
 * so the team can compensate visually: run the demo, see which finger
 * is off, edit the offset entry, reflash master only — no slave change
 * needed. (See memory/project_demo1_position_path.md for why per-motor
 * THETA_OFFSET on the slave doesn't fix this — that's electrical phase,
 * this is mechanical home.)
 *
 * Behaviour:
 *   - base_duty == 0 returns 0 unchanged (don't perturb a SOFTSTOP).
 *   - base_duty > 0 is shifted by home_offset_pct[finger_id] and clamped
 *     to [FINGER_PWM_MIN_PCT, FINGER_PWM_MAX_PCT] so a small offset
 *     can't accidentally push duty below the slave's STOP threshold.
 *   - finger_id out of range returns base_duty unchanged.
 *
 * The offset table lives in finger_motion.c; see comments there for the
 * tuning workflow.
 */
uint8_t finger_motion_apply_home_offset(uint8_t finger_id, uint8_t base_duty);

#endif /* VM_FINGER_MOTION_H */
