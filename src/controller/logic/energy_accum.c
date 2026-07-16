/*
 * energy_accum.c — cumulative motor run-time counter.
 * Contract: energy_accum.h + proposal §3.4.
 *
 * All public APIs NULL-safe; wall/run overflow documented in header at
 * ~49.7 days, which is well past any realistic demo window.
 */

#include "energy_accum.h"

void energy_accum_init(energy_accum_t *e) {
    if (e == NULL) {
        return;
    }
    e->wall_ms       = 0U;
    e->motor_run_ms  = 0U;
    e->command_count = 0U;
}

void energy_accum_tick(energy_accum_t *e, uint32_t dt_ms, uint8_t active_count) {
    if (e == NULL || dt_ms == 0U) {
        return;
    }
    e->wall_ms += dt_ms;
    /* RUN time accumulates when ANY motor is active; active_count is NOT
     * a scale factor (per-motor energy is the caller's concern). */
    if (active_count > 0U) {
        e->motor_run_ms += dt_ms;
    }
}

void energy_accum_record_command(energy_accum_t *e) {
    if (e == NULL) {
        return;
    }
    e->command_count++;
}

uint32_t energy_accum_wall_ms(const energy_accum_t *e) {
    return (e == NULL) ? 0U : e->wall_ms;
}

uint32_t energy_accum_run_ms(const energy_accum_t *e) {
    return (e == NULL) ? 0U : e->motor_run_ms;
}

uint32_t energy_accum_command_count(const energy_accum_t *e) {
    return (e == NULL) ? 0U : e->command_count;
}

uint32_t energy_accum_saved_ws(const energy_accum_t *e) {
    if (e == NULL) {
        return 0U;
    }
    if (e->wall_ms <= e->motor_run_ms) {
        /* Two distinct cases collapse to the same answer (0 W·s saved):
         *   (a) wall_ms == motor_run_ms: a motor was active every tick
         *       since init → no idle time accrued, so no saving to display.
         *   (b) wall_ms <  motor_run_ms: an externally-corrupted struct,
         *       or wrap-around if motor_run_ms incremented further than
         *       wall_ms did (can't happen through the public tick() API,
         *       but a future bug or a uint32 rollover at ~49 days could
         *       make it look that way). Rather than underflow the
         *       subtraction below, bail with 0 — safer than reporting a
         *       garbage 4 G W·s figure on the LCD. */
        return 0U;
    }
    const uint32_t idle_ms = e->wall_ms - e->motor_run_ms;
    /* Promote to uint64 before multiply — at 1 h of pure idle the naive
     * uint32 intermediate (3.6e6 × 3.66e4 = 1.3e11) overflows. Divide
     * back to W·s with /1000 (ms→s) × /1000 (mW→W) folded to 1_000_000. */
    const uint64_t product = (uint64_t)idle_ms * (uint64_t)ENERGY_BASELINE_MW;
    return (uint32_t)(product / 1000000U);
}
