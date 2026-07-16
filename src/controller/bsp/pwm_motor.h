/*
 * pwm_motor.h — 5-channel PWM driver for the Master → Slave VSP signal path.
 *
 * One PWM output per finger (5 in total). The downstream interpretation
 * on the Slave depends on which vendor firmware variant the slave runs;
 * the team has two architectures in flight (see memory entries
 * project_slave_control_choice.md and project_demo1_position_path.md):
 *
 *   (a) DEMO2 speed mode + analog VSP — Master PWM goes through a
 *       board-level RC filter (1 kΩ + 10 µF, ~16 Hz corner), DC level
 *       feeds Slave PA1/AIN6 as `vsp_spd_cmd`, FOC PID closes on RPM.
 *
 *   (b) DEMO1 position mode + direct PWM capture (path actually built
 *       by the previous teammate) — Master PWM goes straight to Slave
 *       PA7/UTU1 capture input (no filter), Slave reads duty as a 0–1000
 *       integer, maps 12 %–95 % linearly to encoder-position target
 *       0–32767 (~half revolution), trapezoidal velocity planner drives
 *       the FOC position loop.
 *
 * Either way, the Master side is the same: emit a clean ~20 kHz PWM at
 * the requested duty. duty 0 → output low, duty 100 → output high. UTU1
 * capture (DEMO1 path) tolerates 122 Hz–80 kHz PWM (period = 0xFFFF at
 * 8 MHz prescaler); the RC filter (DEMO2 path) is well above its
 * 16 Hz corner. 20 kHz is also above audible range so no whine.
 *
 * Pin map (from docs/06_firmware/wiring_master_to_slaves.md §1, which
 * supersedes the older SDD §6.4 TIM1+TIM3 sketch):
 *
 *   motor_id  pin   timer/channel   AF
 *      0      PA6   TIM3_CH1        AF2   → Slave 1
 *      1      PA7   TIM3_CH2        AF2   → Slave 2
 *      2      PB0   TIM3_CH3        AF2   → Slave 3
 *      3      PB1   TIM3_CH4        AF2   → Slave 4
 *      4      PA0   TIM2_CH1        AF1   → Slave 5
 *
 * Carrier: 20 kHz. APB1 timer clock = 84 MHz @ SYSCLK 168 MHz, so PSC = 0
 * and ARR = 4199 gives a period of 4200 ticks = 50 µs = 20 kHz.
 *
 * Direction is OUT OF SCOPE for this driver — the finger_dir_t (CLOSE/OPEN
 * /HOLD) decision is encoded by whatever the Slave-side DEMO2 mod recipe
 * settles on (sign bit on vsp_spd_cmd, separate GPIO direction line, or
 * UART command). pwm_motor only shapes the magnitude. finger_motion.c
 * already returns 0 duty for HOLD and for "command finished", so the
 * caller can drive this API with finger_motion's output unchanged.
 *
 * Conventions matched from audio_capture.c / bsp_clock.c:
 *   - Direct register access against vendor's pm32f4xx.h (no StdPeriph TIM)
 *   - Defensive bounds (out-of-range motor_id is a silent no-op, mirrors
 *     finger_motion's defensive HOLD-fallback for unknown enum values)
 *   - Idempotent init (re-calling pwm_motor_init() is safe but unnecessary)
 *
 * Must be called AFTER bsp_clock_init() (or at least after SystemInit has
 * landed SYSCLK at 168 MHz) — TIM2/TIM3 derive their counter clock from
 * APB1 and the 20 kHz number assumes that tree.
 */
#ifndef PWM_MOTOR_H
#define PWM_MOTOR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Number of finger channels — pinned to 5 by the dexterous-hand design.
 * If a future variant needs N != 5, add the entry to the switch in
 * pwm_motor_set_duty() and bump this constant in lockstep. */
#define PWM_MOTOR_COUNT  5U

/* PWM carrier; documented for tests / scope checks. */
#define PWM_MOTOR_CARRIER_HZ  20000U

/* Maximum duty the driver will physically emit, regardless of what the
 * caller requests. Mirrors the DEMO1 slave's `P_PWM_MAX = 950` (in 0.1 %
 * units, slave APP/H/user_app_sub.h:48): anything above maps to a
 * TargetPos beyond `P_POS_MAX = 32767` and the slave's planner drives
 * the motor against a non-existent encoder position — at best wasted
 * torque, at worst a stalled motor whining against a mechanical stop.
 *
 * Hard clamp here is belt-and-braces: the canonical kws_demo path goes
 * through finger_motion_to_pwm_duty() which already caps at
 * FINGER_PWM_MAX_PCT=95, but ad-hoc debug paths (a teammate poking
 * `pwm_motor_set_duty(0, 100)` to "see full speed") would otherwise
 * skip that gate.
 *
 * If the slave firmware variant changes (e.g. team ever returns to
 * DEMO2-speed mode where 100 % PWM does mean "max RPM" and is safe),
 * raise this to 100. Keep finger_motion.h's FINGER_PWM_MAX_PCT in
 * lockstep — both reflect the same slave-side ceiling. */
#define PWM_MOTOR_SLAVE_MAX_PCT  95U

/* One-shot init: enables GPIOA/B + TIM2/TIM3 clocks, configures the five
 * pins to AF mode at the PWM frequency, sets all duties to 0, starts the
 * timers. Outputs go LOW immediately and stay there until set_duty().
 *
 * Idempotent — calling twice resets all duties to 0 (safe stop). */
void pwm_motor_init(void);

/* Update the duty on one channel.
 *
 *   motor_id : 0..PWM_MOTOR_COUNT-1; out-of-range silently ignored
 *   duty_pct : logical 0..100; values strictly above
 *              PWM_MOTOR_SLAVE_MAX_PCT (=95) are silently clamped to
 *              that ceiling. 0 is preserved exactly so SOFTSTOP works.
 *              So the actual emitted range is { 0 } ∪ [1, 95].
 *
 * The clamp on the upper end protects the DEMO1 slaves from a TargetPos
 * overshoot — see PWM_MOTOR_SLAVE_MAX_PCT comment above. Note this means
 * the function can NEVER produce always-high output for the current
 * slave config; that's deliberate.
 *
 * The new duty takes effect at the next timer update event (≤ 50 µs later)
 * via the CCR preload, so a duty change is glitch-free even mid-cycle. */
void pwm_motor_set_duty(uint8_t motor_id, uint8_t duty_pct);

/* Force all 5 channels to 0 % duty. Use for emergency stop / fault
 * recovery; keeps timers running so subsequent set_duty() calls work
 * without re-init. */
void pwm_motor_stop_all(void);

#ifdef __cplusplus
}
#endif
#endif /* PWM_MOTOR_H */
