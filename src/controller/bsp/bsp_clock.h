/*
 * bsp_clock.h — System clock + 1 ms tick utilities for the audio
 * + KWS firmware.
 *
 * Clock tree (SDD §3.1, ADR-005):
 *   HSE 25 MHz crystal -> main PLL -> SYSCLK = HCLK = 168 MHz
 *                                 -> APB2 = 84 MHz, APB1 = 42 MHz
 *   HSE -> PLLI2S -> I²S2 master clock (PC6 MCK)
 *
 * The HSE-PLL bring-up itself lives in vendor
 * `Libraries/CMSIS/PM32F4xx/Source/system_pm32f4xx.c::SystemInit()` —
 * compile that vendor file with `-DSYSCLK_HSE_PLL_FREQ_168MHz` and
 * `-DSYSCLK_SOURCE=SYSCLK_SRC_PLL` and the linker pulls it in over
 * the weak `SystemInit` stub in startup_pm32f407.S. PLLI2S is also
 * configured by the same SystemInit. We do NOT re-implement that —
 * any delta would silently mis-clock the WM8978 / I²S2 chain and
 * the codec sync would fail with no visible symptom (clock too high
 * -> noise; too low -> aliased speech).
 *
 * This header is for the *post-SystemInit* helpers we need ourselves:
 *
 *   bsp_clock_init()    one-shot SysTick @ 1 ms tick
 *   bsp_clock_delay_ms  blocking delay
 *   bsp_clock_now_ms    monotonic ms counter for energy_accum etc.
 *
 * The hello/main.c busy-loop delay is calibrated for HSI 16 MHz; once
 * SystemInit jumps SYSCLK to 168 MHz that loop runs ~10× too fast and
 * the visual blink stops being a useful smoke. Audio capture and the
 * PTT state machine need actual ms timing, hence SysTick.
 */
#ifndef BSP_CLOCK_H
#define BSP_CLOCK_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* SDD §3.1 target. Should equal SystemCoreClock after SystemInit;
 * if you measure something else on PC6 / scope, re-check the
 * SYSCLK_HSE_PLL_FREQ_168MHz define in the Makefile. */
#define BSP_CLOCK_SYSCLK_HZ   168000000U

/* Configure SysTick for a 1 kHz tick (1 ms / count). Idempotent —
 * safe to call twice. Must run AFTER SystemInit has landed SYSCLK
 * at 168 MHz, otherwise the tick rate is wrong. */
void bsp_clock_init(void);

/* Blocking delay. `ms == 0` returns immediately. */
void bsp_clock_delay_ms(uint32_t ms);

/* Monotonic millisecond counter since `bsp_clock_init()`. Wraps at
 * ~49.7 days (uint32 ms). For energy_accum the delta is what matters
 * so wrap is safe; for absolute timestamps caller must handle wrap. */
uint32_t bsp_clock_now_ms(void);

#ifdef __cplusplus
}
#endif
#endif /* BSP_CLOCK_H */
