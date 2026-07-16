/*
 * pm30225v_telemetry_tx.h — PM30225V → PM32F407 UART telemetry TX.
 *
 * Contract: docs/06_firmware/ADR.md §ADR-003 — 6-byte fixed-length
 * frame emitted every ~10 ms from UserControlMode() tail.
 *
 *   out[0] = 0xAA                                      header
 *   out[1] = (ibus >> 8) & 0xFF                        bus-current MSB
 *   out[2] =  ibus       & 0xFF                        bus-current LSB
 *   out[3] = (spd  >> 8) & 0xFF                        speed MSB
 *   out[4] =  spd        & 0xFF                        speed LSB
 *   out[5] = out[1] ^ out[2] ^ out[3] ^ out[4]         XOR checksum
 *
 * The encoder layer is pure C11 and bit-parity tested against the
 * controller-side reference (src/controller/logic/telemetry_packet.c).
 * The on-target UART-send glue lives in a separate translation unit
 * (pm30225v_telemetry_on_target.c — see README.md §Integration) so the
 * host test suite doesn't drag vendor HAL headers in.
 *
 * Five-finger build: expected flashed onto all 5 PM30225V KXB EVBs. A
 * per-board FINGER_ID compile define (0..4) is injected by the Keil
 * project per instructions in README.md so the produced .axf is named
 * distinctly and the runtime can print it at boot (optional telemetry
 * extension; not part of the 6-byte frame).
 */

#ifndef PM30225V_TELEMETRY_TX_H
#define PM30225V_TELEMETRY_TX_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PM30225V_TELEMETRY_FRAME_LEN   6U
#define PM30225V_TELEMETRY_HEADER_BYTE 0xAAU

/* XOR-fold `len` bytes starting at `data`. NULL-safe (returns 0). */
uint8_t pm30225v_telemetry_xor(const uint8_t *data, size_t len);

/* Build a 6-byte ADR-003 frame into `out`. Caller owns the buffer;
 * no bounds checking — always writes exactly PM30225V_TELEMETRY_FRAME_LEN
 * bytes. */
void pm30225v_telemetry_tx_build_frame(uint16_t ibus,
                                       uint16_t spd,
                                       uint8_t  out[PM30225V_TELEMETRY_FRAME_LEN]);

/* On-target integration entrypoint. Implemented by
 * pm30225v_telemetry_on_target.c; compiled only under ARMCC (Keil
 * µVision PM30225V sample project) because it reads vendor globals
 * (gS_Motor / LIB_OB_MOTOR_SPD) and pokes UART1 registers directly.
 *
 * Declared here (behind the same __CC_ARM gate as the definition) so
 * UserControlMode() callers don't need a hand-rolled `extern void` at
 * the call site — a signature drift then would only show up at link
 * time instead of as a C11 implicit-declaration warning. */
#if defined(__CC_ARM)
void pm30225v_telemetry_tick(void);
#endif

#ifdef __cplusplus
}
#endif

#endif /* PM30225V_TELEMETRY_TX_H */
