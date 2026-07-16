/*
 * pm30225v_telemetry_tx.c — encoder implementation.
 *
 * Bit-parity with src/controller/logic/telemetry_packet.c is enforced
 * by tests/test_pm30225v_telemetry_tx.c. Keep the two in sync; any
 * deviation here would drift the wire format that the controller's
 * RX parser expects (RX parser pending, issue #8 follow-up).
 *
 * ARMCC-portable: no libc beyond <stdint.h> / <stddef.h>. Compiles
 * clean under ARMCC v5.06 (PM30225V closed-lib ABI) and host GCC.
 */

#include "pm30225v_telemetry_tx.h"

uint8_t pm30225v_telemetry_xor(const uint8_t *data, size_t len) {
    uint8_t acc = 0U;
    if (data == NULL) {
        return 0U;
    }
    for (size_t i = 0U; i < len; ++i) {
        acc ^= data[i];
    }
    return acc;
}

void pm30225v_telemetry_tx_build_frame(uint16_t ibus,
                                       uint16_t spd,
                                       uint8_t  out[PM30225V_TELEMETRY_FRAME_LEN]) {
    out[0] = PM30225V_TELEMETRY_HEADER_BYTE;
    out[1] = (uint8_t)((ibus >> 8) & 0xFFU);
    out[2] = (uint8_t)( ibus       & 0xFFU);
    out[3] = (uint8_t)((spd  >> 8) & 0xFFU);
    out[4] = (uint8_t)( spd        & 0xFFU);
    out[5] = pm30225v_telemetry_xor(&out[1], 4U);
}
