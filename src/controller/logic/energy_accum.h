/*
 * energy_accum.h — cumulative motor run-time counter for the LCD
 * energy-savings display (proposals/proposal_A_VoiceMotion.md §3.4).
 *
 * The demo story: compared to "traditional always-on" continuous-running
 * motors (baseline 5 × 7.32 W = 36.6 W), VoiceMotion runs motors only
 * during commanded gestures, so the LCD shows:
 *
 *     Commands:  12
 *     Run time:  47 s      <-- sum of ticks with any motor active
 *     Saved:   ~1570 W·s   <-- (wall_time - run_time) × baseline power
 *
 * This module accumulates those counters. Wall time is delivered via
 * a tick callback from the caller (typically a 1 ms SysTick or 100 ms
 * polling loop); the module stays time-source agnostic and pure-C so
 * tests can drive it with a synthetic tick stream.
 *
 * All state is caller-owned (energy_accum_t passed by pointer) — no
 * globals — so multiple instances can coexist if needed.
 *
 * Pure C, no hardware includes — host-testable from tests/.
 */

#ifndef VM_ENERGY_ACCUM_H
#define VM_ENERGY_ACCUM_H

#include "hand_control.h"   /* HAND_FINGER_COUNT — single source of truth */
#include <stddef.h>
#include <stdint.h>

/* Full-hand "always-on" baseline power for the saved-energy computation.
 * 7.32 W per B1044 at rated operation (proposal §3.1), 5 motors total.
 * Kept as integer milliwatts so all arithmetic is integer; HAND_FINGER_COUNT
 * is sourced from hand_control.h so this module stays in sync if the
 * finger count ever changes. */
#define ENERGY_BASELINE_PER_MOTOR_MW   7320U   /* 7.32 W, rated */
#define ENERGY_BASELINE_MW \
    (ENERGY_BASELINE_PER_MOTOR_MW * HAND_FINGER_COUNT)

typedef struct {
    uint32_t wall_ms;           /* total wall-clock ticks since init */
    uint32_t motor_run_ms;      /* ticks with >= 1 motor active */
    uint32_t command_count;     /* number of completed gestures observed */
} energy_accum_t;

void     energy_accum_init(energy_accum_t *e);

/*
 * Advance the accumulator by dt_ms of wall-clock time. The third
 * parameter `active_count` is interpreted as a BOOLEAN: run-time credits
 * dt_ms whenever ≥ 1 motor is active. The numeric value is NOT a scale
 * factor — per-motor energy attribution is the caller's concern.
 * (Named `active_count` rather than `any_active` so the caller can
 * pass their existing motor-count variable without a conditional.)
 * Safe to call with e == NULL, dt_ms == 0, or active_count == 0.
 */
void     energy_accum_tick(energy_accum_t *e, uint32_t dt_ms, uint8_t active_count);

/*
 * Record that one commanded gesture has just completed (typically called
 * from the PTT state machine's EXECUTING -> IDLE transition, regardless
 * of whether any motor was active).
 */
void     energy_accum_record_command(energy_accum_t *e);

/* Simple queries. All NULL-safe, return 0 on NULL. */
uint32_t energy_accum_wall_ms(const energy_accum_t *e);
uint32_t energy_accum_run_ms(const energy_accum_t *e);
uint32_t energy_accum_command_count(const energy_accum_t *e);

/*
 * Saved energy in watt-seconds relative to the "always-on baseline"
 * (HAND_FINGER_COUNT × 7.32 W running 24/7). Equation:
 *     saved_ws = (wall_ms - run_ms) × baseline_mW / 1_000_000
 * Intermediate product is computed in uint64 so the multiplication does
 * not overflow: at even ~1 hour of pure idle the naive uint32 product
 * (3.6e6 ms × 3.66e4 mW ≈ 1.3e11) already exceeds UINT32_MAX. The
 * counters `wall_ms` / `motor_run_ms` themselves are uint32 and wrap at
 * ~49.7 days of wall time — well beyond any demo window but documented
 * so the caller knows not to run the accumulator unbounded.
 *
 * Integer truncation in the /1_000_000 step costs at most ±1 W·s of
 * precision, which is below the LCD's integer W·s display resolution.
 */
uint32_t energy_accum_saved_ws(const energy_accum_t *e);

#endif /* VM_ENERGY_ACCUM_H */
