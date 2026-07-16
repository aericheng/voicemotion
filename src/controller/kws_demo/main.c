/*
 * main.c — M3 milestone smoke test (audio capture -> MFCC -> TFLM -> label).
 *
 * Boots, configures the WM8978 codec via I²C1, drains 16 kHz int16 PCM
 * through I²S2_EXT + DMA1 Stream3 into a 16000-sample ring (audio_capture
 * from M2), then loops forever: every ~1.1 s it snapshots the ring,
 * runs kws_engine_process(), and prints the decision over USART1.
 *
 * The point of this firmware is to prove the full PCM -> MFCC -> TFLM ->
 * confidence chain can run end-to-end on the PM32F407 EVB. PTT integration
 * (button + state machine, SW3/PC13/TAMPER per the team's wiring spec
 * `docs/06_firmware/wiring_master_to_slaves.md`) is M4; here we just
 * sample on a fixed cadence and print every decision.
 *
 * Pinout (PM32F407 EVB, see SDD §3.1):
 *   PC3       blue LED D48        — heartbeat blink
 *   PA9       USART1 TX, AF7      — log @ 115200 8N1 to USB-UART bridge
 *   PB12/13/15  I²S2 LRCK/CK/SD   — driven by master path
 *   PB14      I²S2_EXT SD (RX)    — codec ADC -> PM32F407
 *   PC6       I²S2 MCK            — master clock to codec (PLLI2S)
 *   PB8/PB9   I²C1 SCL/SDA, AF4   — codec register config
 *
 * Expected serial output, each cycle (1.1 s):
 *
 *   M3 KWS demo
 *   SystemCoreClock = 168000000
 *   audio_capture_init OK
 *   kws_engine_init OK
 *   tflm_arena_used = 27384 bytes (of 51200 alloc)
 *   tflm_input_scale = 0.048869   zp = 12
 *   ----
 *   #1  label=5 conf=224 accepted=0   (silence — no speech yet)
 *   #2  label=5 conf=219 accepted=0
 *   ... user speaks "grasp" ...
 *   #7  label=0 conf=237 accepted=1   (GRASP detected)
 *   ...
 *
 * If `kws_engine_init OK` doesn't print, audio path or TFLM init failed —
 * `kws_engine_last_error()` will tell you which.
 *
 * If the loop runs but every decision is `label=5 accepted=0`, either
 * the mic is silent (J88/J90/J93/J94 jumpers? mic gain?) or the model
 * doesn't recognise the keyword (re-train? mic vs training-mic mismatch?).
 */

#include <stdint.h>

#include "pm32f4xx.h"

#include "audio_capture.h"
#include "bsp_clock.h"
#include "kws_engine.h"
#include "tflm_wrapper.h"
#include "hand_control.h"
#include "finger_motion.h"
#include "pwm_motor.h"

/* Two layers each define the slave's PWM ceiling: finger_motion's
 * FINGER_PWM_MAX_PCT (mapping layer) and pwm_motor's
 * PWM_MOTOR_SLAVE_MAX_PCT (driver-level clamp). Both reflect the SAME
 * slave-side P_PWM_MAX = 950 (units: 0.1 %). Static-assert them equal
 * so a future tuning that updates only one fails to build instead of
 * silently producing a TargetPos overshoot at runtime. */
_Static_assert(PWM_MOTOR_SLAVE_MAX_PCT == FINGER_PWM_MAX_PCT,
               "PWM_MOTOR_SLAVE_MAX_PCT and FINGER_PWM_MAX_PCT must "
               "stay in lockstep — see slave APP/H/user_app_sub.h:48");

/* SEGGER RTT — byte-stream diag over J-Link SWD, parallel to USART1.
 * On boards where the on-board CH340 -> PA9 path is broken (e.g. our
 * EVB instances on 2026-05-09), JLinkRTTViewer.exe gives us the same
 * stream the on-board UART would. Auto-init on first call.
 */
#include "SEGGER_RTT.h"

/* Phase 8 H4 inference latency: use SysTick-based bsp_clock_now_ms()
 * (1 ms resolution).  We tried DWT->CYCCNT for sub-µs precision but
 * PM32F407's CPU side returns 0x40000001 for any read of 0xE0001004
 * regardless of CYCCNTENA state — apparently the chip gates CYCCNT
 * to debugger-AP only, even though the AHB-AP path (J-Link) sees the
 * counter incrementing normally.  SysTick is universally accessible
 * + 1 ms is plenty for ~50-300 ms inference timing.
 */


/* ----- Local LED + USART helpers (same pattern as audio_demo) -------- */

static void led_init(void)
{
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOCEN;
    GPIOC->MODER   &= ~(3U << (3U * 2U));
    GPIOC->MODER   |=  (1U << (3U * 2U));
    GPIOC->OTYPER  &= ~(1U << 3U);
    GPIOC->OSPEEDR &= ~(3U << (3U * 2U));
    GPIOC->PUPDR   &= ~(3U << (3U * 2U));
}
static inline void led_toggle(void) { GPIOC->ODR ^= (1U << 3U); }

static void usart1_init(void)
{
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN;
    RCC->APB2ENR |= RCC_APB2ENR_USART1EN;

    GPIOA->MODER   &= ~(3U << (9U * 2U));
    GPIOA->MODER   |=  (2U << (9U * 2U));
    GPIOA->AFRH    &= ~(0xFU << ((9U - 8U) * 4U));
    GPIOA->AFRH    |=  (7U   << ((9U - 8U) * 4U));
    GPIOA->OSPEEDR |= (3U << (9U * 2U));

    /* APB2 = SystemCoreClock / 2 (HPRE=1, PPRE2=2 for our 168 MHz tree). */
    const uint32_t pclk2 = SystemCoreClock / 2U;
    USART1->BRR = (pclk2 + (115200U / 2U)) / 115200U;
    USART1->CR1 = USART_CR1_TE | USART_CR1_UE;
}

static void usart1_putc(char c) {
    while (!(USART1->SR & USART_SR_TXE)) { }
    USART1->DR = (uint8_t)c;
    /* Fan out to J-Link RTT buffer 0 — non-blocking, drops if full. */
    SEGGER_RTT_Write(0, &c, 1);
}
static void usart1_puts(const char *s) { while (*s) usart1_putc(*s++); }

static void usart1_print_u32(uint32_t v) {
    char buf[11]; int n = 0;
    if (v == 0U) { usart1_putc('0'); return; }
    while (v > 0U) { buf[n++] = (char)('0' + (v % 10U)); v /= 10U; }
    while (n--) usart1_putc(buf[n]);
}

/* ----- Application ---------------------------------------------------- */

/* Snapshot buffer for audio_capture_get_last_second. 32 KB BSS — same
 * size as audio_demo. */
static int16_t g_capture_snapshot[AUDIO_CAPTURE_RING_SAMPLES];

/* Active 5-finger set-point. Each entry is the CURRENT commanded pose
 * for that finger; the master re-emits it every tick until a new
 * accepted KWS decision overwrites it. Boot state = all HOLD / duty 0
 * → finger_motion_to_pwm_duty() returns 0 → all slaves SOFTSTOP, so
 * the hand sits limp until the first command.
 *
 * Why set-point and not a time-varying ramp:
 *   The slaves run DEMO1 + position-loop + their own Trapezoidal_Planning.
 *   Each PWM duty value the master sends maps to an absolute encoder
 *   position TARGET; the slave's planner handles the smooth move to it.
 *   If the master ALSO ramps (which an earlier draft did via
 *   finger_motion_sample_duty over duration_ms) you get two trapezoidal
 *   planners fighting and the visible result is finger goes soft→bend→
 *   bend→soft as elapsed crosses duration_ms — bad for demo. So master
 *   sends ONE constant set-point per gesture, slave smooths the move.
 *
 * Why no "gesture done → stop_all":
 *   Position-mode "done" is meaningless — the slave is HOLDing the
 *   target with PID, which is exactly what we want for a frozen pose
 *   (hand stays curled after GRASP, stays open after RELEASE, etc.).
 *   Calling pwm_motor_stop_all() at duration_ms expiry would drop all
 *   PIDs into SOFTSTOP and let gravity / tendon return springs pull
 *   the hand back to its mechanical home — visible "hand collapses
 *   right after gesture" demo killer. Only STOP / boot / RELEASE-to-
 *   limp paths zero the duty, and those go through hand_control_plan
 *   emitting HOLD/0 entries which to_pwm_duty maps to 0 naturally.
 *
 * finger_cmd_t.duration_ms is therefore IGNORED on this path. Kept in
 * the struct for forward-compat with a possible DEMO2-speed firmware
 * variant where time-varying duty would matter again.
 *
 * Preempt: a new accepted decision OVERWRITES this array immediately.
 * Post-CMSIS-NN inference cadence is ~150-200 ms (commit 7232655),
 * well below the 500 ms a "natural" gesture might want to settle, so
 * back-to-back GRASP→RELEASE is the common case rather than rare. */
static finger_cmd_t g_active_plan[HAND_FINGER_COUNT] = {
    { 0U, FINGER_DIR_HOLD, 0U, 0U },
    { 1U, FINGER_DIR_HOLD, 0U, 0U },
    { 2U, FINGER_DIR_HOLD, 0U, 0U },
    { 3U, FINGER_DIR_HOLD, 0U, 0U },
    { 4U, FINGER_DIR_HOLD, 0U, 0U },
};

/* Re-emit the current set-point on every tick. Cheap (5 register
 * writes) and idempotent — slave only reacts to PWM duty changes via
 * its UTU1 capture, so re-writing the same CCR is a no-op on the wire.
 * No elapsed-ms tracking, no is_done check. */
static void apply_active_plan(void)
{
    for (uint8_t i = 0U; i < HAND_FINGER_COUNT; ++i) {
        const finger_cmd_t cmd = g_active_plan[i];
        const uint8_t pwm      = finger_motion_to_pwm_duty(cmd.direction, cmd.duty_pct);
        const uint8_t final    = finger_motion_apply_home_offset(cmd.motor_id, pwm);
        pwm_motor_set_duty(cmd.motor_id, final);
    }
}

int main(void)
{
    /* Init RTT FIRST so we get a control block even if a downstream init
     * hangs.  J-Link side can then attach JLinkRTTLogger and see what
     * stage we got to.  Without this, a hang inside bsp_clock_init() etc.
     * would silently kill all diagnostics. */
    SEGGER_RTT_Init();
    SEGGER_RTT_WriteString(0, "\r\n[RTT] alive, pre-init\r\n");

    /* Defensive NVIC sweep. With J63 jumper set to BOOT0↔GND (Phase 8
     * H1 hardware fix) the chip naturally boots from User Flash via the
     * normal Reset_Handler path, which already clears NVIC. So this
     * sweep is now redundant for the common case. Kept because:
     *   1. If J63 ever moves back, J-Link "SetPC + g" bypass leaves
     *      NVIC in BootROM's leftover state (BootROM uses DMA1 for USB
     *      DFU and may leave pending IRQ bits) — sweep undoes that.
     *   2. Idempotent + cheap (~24 cycles); can't hurt.                 */
    for (int i = 0; i < 8; ++i) {
        NVIC->ICER[i] = 0xFFFFFFFFU;  /* disable all IRQs */
        NVIC->ICPR[i] = 0xFFFFFFFFU;  /* clear pending all IRQs */
    }
    SEGGER_RTT_WriteString(0, "[RTT] NVIC cleared\r\n");

    bsp_clock_init();
    SEGGER_RTT_WriteString(0, "[RTT] bsp_clock_init done\r\n");
    led_init();
    usart1_init();

    /* PWM driver — TIM3_CH1-4 + TIM2_CH1, all duties = 0 after init.
     * Safe to call before audio: the 5 PWM pins (PA0/PA6/PA7/PB0/PB1)
     * don't overlap any audio/I²C/I²S pin. */
    pwm_motor_init();
    SEGGER_RTT_WriteString(0, "[RTT] pwm_motor_init done\r\n");

    usart1_puts("\r\nM3 KWS demo + M4 motor glue\r\n");
    usart1_puts("SystemCoreClock = ");
    usart1_print_u32(SystemCoreClock);
    usart1_puts("\r\n");

    /* Audio path -------------------------------------------------------*/
    SEGGER_RTT_WriteString(0, "[RTT] calling audio_capture_init...\r\n");
    audio_capture_init();
    SEGGER_RTT_WriteString(0, "[RTT] audio_capture_init returned\r\n");
    /* Phase 8 H1 verification: don't bail on codec init failure — let TFLM
     * still init so we can verify the KWS engine path (H1/H2/H3) on the
     * chip independently of the audio hardware (H6/H7/H8). */
    int audio_ok = (audio_capture_get_last_error() == AUDIO_CAPTURE_OK);
    if (!audio_ok) {
        usart1_puts("WARN: audio_capture_init failed (codec/jumpers?) — continuing\r\n");
    } else {
        usart1_puts("audio_capture_init OK\r\n");
    }

    /* KWS engine -------------------------------------------------------*/
    if (kws_engine_init() != KWS_ENGINE_OK) {
        usart1_puts("ERROR: kws_engine_init failed (TFLM AllocateTensors?)\r\n");
        for (;;) { led_toggle(); bsp_clock_delay_ms(100U); }
    }
    usart1_puts("kws_engine_init OK\r\n");

    usart1_puts("tflm_arena_used = ");
    usart1_print_u32((uint32_t)tflm_used_arena_bytes());
    usart1_puts(" bytes\r\n");

    if (audio_ok) {
        audio_capture_start();
    }
    usart1_puts("---- inference loop ----\r\n");

    uint32_t cycle = 0U;
    for (;;) {
        /* No sleep — inference itself takes ~2.5 s, plenty for the
         * ring to fill. Phase 8 H4 baseline is the bottleneck;
         * adding sleep here just makes audio coverage worse. */
        ++cycle;

        if (audio_ok) {
            audio_capture_get_last_second(g_capture_snapshot);
        } else {
            /* No real audio — feed silence to verify TFLM pipeline runs. */
            for (uint32_t i = 0; i < AUDIO_CAPTURE_RING_SAMPLES; ++i) {
                g_capture_snapshot[i] = 0;
            }
        }

        /* Phase 8 H6: track audio peak amplitude. Real speech should
         * peak ~ ±2000-8000 (int16, post mic + WM8978 gain ≈ 35).
         * Near-zero means: mic dead, J88/J90/J93/J94 not jumpered, or
         * codec ADC silent. */
        int32_t peak = 0;
        for (uint32_t i = 0; i < AUDIO_CAPTURE_RING_SAMPLES; ++i) {
            int32_t s = g_capture_snapshot[i];
            if (s < 0) s = -s;
            if (s > peak) peak = s;
        }

        const uint32_t t0_ms = bsp_clock_now_ms();
        kws_decision_t d = kws_engine_process(g_capture_snapshot);
        const uint32_t dt_ms = bsp_clock_now_ms() - t0_ms;

        usart1_puts("#");
        usart1_print_u32(cycle);
        usart1_puts("  label=");
        usart1_print_u32((uint32_t)d.label);
        usart1_puts(" conf=");
        usart1_print_u32((uint32_t)d.confidence_q8);
        usart1_puts(" accepted=");
        usart1_print_u32((uint32_t)d.accepted);
        usart1_puts(" dt_ms=");
        usart1_print_u32(dt_ms);
        usart1_puts(" peak=");
        usart1_print_u32((uint32_t)peak);
        usart1_puts("\r\n");

        /* Accepted decision → overwrite the 5-finger set-point. The
         * planner returns 0 for SILENCE / UNKNOWN / DEMO so those
         * decisions don't disturb the current pose (hand stays where
         * it was). STOP returns 5× HOLD → set-point goes to 0% PWM →
         * slaves enter SOFTSTOP and the hand goes limp. */
        if (d.accepted) {
            finger_cmd_t new_plan[HAND_FINGER_COUNT];
            const uint8_t n = hand_control_plan((kws_label_t)d.label, new_plan);
            if (n > 0U) {
                for (uint8_t i = 0U; i < n; ++i) {
                    g_active_plan[i] = new_plan[i];
                }
                usart1_puts("  -> plan loaded (");
                usart1_print_u32((uint32_t)n);
                usart1_puts(" fingers)\r\n");
            }
        }

        /* Re-emit the current set-point. Idempotent if unchanged; the
         * slaves hold their commanded position via internal PID until
         * we change the set-point or send 0 % (SOFTSTOP). */
        apply_active_plan();

        led_toggle();
    }
}
