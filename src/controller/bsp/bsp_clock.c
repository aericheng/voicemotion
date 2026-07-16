/*
 * bsp_clock.c — SysTick-based ms timing.
 *
 * The clock-tree bring-up itself is owned by vendor's SystemInit; this
 * file only adds the SysTick interrupt that gives us monotonic-ms +
 * blocking-ms-delay for the audio + PTT layers.
 *
 * SysTick fires at 1 kHz: the SCB clock is HCLK (168 MHz), reload
 * value = 168_000 - 1 → one IRQ every 1 ms. The CMSIS-Core
 * `SysTick_Config` helper does the configuration + NVIC enable + set
 * VAL=0; we just supply the reload count derived from SystemCoreClock
 * (which SystemInit already updated to 168_000_000).
 */

#include "bsp_clock.h"
#include "pm32f4xx.h"

static volatile uint32_t s_ms_ticks = 0;

/* CMSIS-Core SysTick handler name. The startup_pm32f407.S vector
 * table aliases this weakly to Default_Handler; defining it here
 * (non-weak) overrides the alias at link time. */
void SysTick_Handler(void)
{
    s_ms_ticks++;
}

void bsp_clock_init(void)
{
    /* SysTick_Config returns 1 if the reload value would not fit in 24
     * bits — only happens if SystemCoreClock is hugely off (e.g. SystemInit
     * never ran). Spin in that case so a debugger break here is the
     * obvious failure mode. */
    if (SysTick_Config(SystemCoreClock / 1000U) != 0U) {
        for (;;) { /* SystemInit didn't run / clock tree is wrong */ }
    }
    s_ms_ticks = 0U;
}

void bsp_clock_delay_ms(uint32_t ms)
{
    if (ms == 0U) {
        return;
    }
    const uint32_t start = s_ms_ticks;
    /* Subtraction-then-compare handles the uint32 wrap correctly: a tick
     * just before the wrap and the next tick after still produce a
     * `(now - start) == 1` because of two's-complement subtraction. */
    while ((s_ms_ticks - start) < ms) {
        __asm__ volatile("nop");
    }
}

uint32_t bsp_clock_now_ms(void)
{
    return s_ms_ticks;
}
