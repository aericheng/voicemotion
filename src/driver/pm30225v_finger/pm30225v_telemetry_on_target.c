/*
 * pm30225v_telemetry_on_target.c — ARMCC-only UART1 TX glue.
 *
 * This file is EXCLUDED from the host test build (tests/Makefile). It
 * references vendor globals and HAL functions that only exist inside
 * the Keil µVision PM30225V sample project after the integration patch
 * from README.md §Integration has been applied. Do not try to compile
 * this on the host — the encoder layer (pm30225v_telemetry_tx.c) is
 * already host-testable on its own.
 *
 * Expected call site:
 *   Inside APP/C/user_app_sub.c → UserControlMode() tail, after the FOC
 *   loop has updated gS_Motor.mS_Ctr.unIbus + the LIB_OB_MOTOR_SPD
 *   observer output.
 *
 * Expected UART config (set up in user_app_main.c → main() init phase,
 * see README.md §UART init):
 *   UART1, 115200 8N1, TX only. Pin assignment per vendor board.h —
 *   default on KXB EVB routes UART1_TX to the silk-labelled header.
 */

/* Strictly ARMCC-only: `__CC_ARM` is defined by Keil's ARMCC v5
 * (and nothing else). `__arm__` / `__TARGET_ARCH_7_M` are also set by
 * arm-none-eabi-gcc, which does NOT have the vendor HAL headers
 * available in this repo checkout and would fail to find PM30225.h.
 * Keep this guard narrow so a future host arm-gcc cross-compile job
 * won't accidentally drag this TU in. */
#if defined(__CC_ARM)

/* Vendor headers. These paths resolve only inside the Keil µVision
 * project; they do NOT exist in this host checkout because vendor/ is
 * gitignored (CLAUDE.md §5). */
#include "PM30225.h"
#include "PM30225_user.h"

#include "pm30225v_telemetry_tx.h"

/* Vendor globals (gS_Motor, LIB_OB_MOTOR_SPD) are declared by the
 * vendor headers included above. Do NOT add local `extern` stubs here:
 * re-declaring gS_Motor with a different anonymous struct type would
 * conflict with the vendor's real typedef and break the ARMCC build.
 */

/* Absolute value helper — portable int16 abs without <stdlib.h>. */
static uint16_t abs_i16(int16_t v) {
    return (v < 0) ? (uint16_t)(-(int32_t)v) : (uint16_t)v;
}

/* Blocking single-byte UART1 send.
 *
 * Uses the vendor's REG_USART direct register macros rather than the
 * higher-level HAL (which reserves buffers that collide with the FOC
 * critical-section timing). At 115200 baud one byte takes ~87 µs; six
 * bytes ≈ 520 µs worst-case, well under the 10 ms UserControlMode()
 * tick budget (~5 % of one period).
 */
static void usart1_tx_byte(uint8_t b) {
    /* Wait until the UART1 transmit data register is empty (TXE=1,
     * i.e. ready to accept the next byte). The flag name TXE means
     * "TX data-register Empty" on PM30225 — NOT "FIFO fully shifted
     * out" (TC/transmission-complete). The distinction matters when
     * debugging: a stuck TXE implies the UART is disabled or clocked
     * wrong, not that the wire is stuck low. */
    while ((REG_USART1_STATUS & REG_USART_STATUS_TXE_Msk) == 0U) { }
    REG_USART1_DATA = (uint32_t)b;
}

/* Public entry — call every UserControlMode() tick.
 *
 * Reads current bus amps (already in raw ADC counts; the PM32F407
 * side converts to Amps using the shared PGA/sense scaling constants
 * — see proposal_A §5.2 for the conversion table). Signed speed is
 * stored as int16 two's-complement; we emit the absolute value so the
 * 16-bit payload can represent up to ~214 rpm × 10 (per LIB_OB_MOTOR_SPD
 * scaling) without sign-bit gymnastics.
 */
void pm30225v_telemetry_tick(void) {
    uint8_t frame[PM30225V_TELEMETRY_FRAME_LEN];
    pm30225v_telemetry_tx_build_frame(
        gS_Motor.mS_Ctr.unIbus,
        abs_i16(LIB_OB_MOTOR_SPD),
        frame);
    for (size_t i = 0U; i < PM30225V_TELEMETRY_FRAME_LEN; ++i) {
        usart1_tx_byte(frame[i]);
    }
}

#endif /* ARMCC target */
