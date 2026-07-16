/*
 * telemetry_packet.h — PM30225V → PM32F407 UART telemetry frame builder.
 *
 * Frame layout per docs/06_firmware/ADR.md §ADR-003:
 *     out[0] = 0xAA                                      header
 *     out[1] = (ibus >> 8) & 0xFF                        bus-current MSB
 *     out[2] =  ibus       & 0xFF                        bus-current LSB
 *     out[3] = (spd  >> 8) & 0xFF                        speed MSB
 *     out[4] =  spd        & 0xFF                        speed LSB
 *     out[5] = out[1] ^ out[2] ^ out[3] ^ out[4]         XOR checksum
 *
 * Pure C, no hardware includes — host-testable from tests/.
 */

#ifndef VM_TELEMETRY_PACKET_H
#define VM_TELEMETRY_PACKET_H

#include <stddef.h>
#include <stdint.h>

#define TELEMETRY_FRAME_LEN   6U
#define TELEMETRY_HEADER_BYTE 0xAAU

/* XOR-fold `len` bytes starting at `data`.
 * NULL-safe: if `data == NULL`, returns 0 regardless of `len`.
 * If `len == 0`, returns 0 (caller may pass NULL safely). */
uint8_t telemetry_xor(const uint8_t *data, size_t len);

void telemetry_build_frame(uint16_t ibus,
                           uint16_t spd,
                           uint8_t  out[TELEMETRY_FRAME_LEN]);

#endif /* VM_TELEMETRY_PACKET_H */
