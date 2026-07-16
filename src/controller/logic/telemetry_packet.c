/*
 * telemetry_packet.c — PM30225V → PM32F407 UART telemetry frame builder.
 * Contract: docs/06_firmware/ADR.md §ADR-003.
 */

#include "telemetry_packet.h"

uint8_t telemetry_xor(const uint8_t *data, size_t len) {
    uint8_t acc = 0U;
    if (data == NULL) {
        return 0U;
    }
    for (size_t i = 0U; i < len; ++i) {
        acc ^= data[i];
    }
    return acc;
}

void telemetry_build_frame(uint16_t ibus,
                           uint16_t spd,
                           uint8_t  out[TELEMETRY_FRAME_LEN]) {
    out[0] = TELEMETRY_HEADER_BYTE;
    out[1] = (uint8_t)((ibus >> 8) & 0xFFU);
    out[2] = (uint8_t)( ibus       & 0xFFU);
    out[3] = (uint8_t)((spd  >> 8) & 0xFFU);
    out[4] = (uint8_t)( spd        & 0xFFU);
    out[5] = telemetry_xor(&out[1], 4U);
}
