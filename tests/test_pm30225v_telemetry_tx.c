/*
 * test_pm30225v_telemetry_tx.c — driver-side (PM30225V sample) TX encoder
 * must be byte-for-byte identical to the controller-side reference
 * (src/controller/logic/telemetry_packet.c) that PR #1 already covered
 * with 10 unit tests.
 *
 * Why duplicate the encoder: the controller side is GCC/host-testable;
 * the driver side compiles under Keil µVision + ARMCC for the PM30225V
 * `PM30225_LIB_V1P4.lib`. The two share nothing but the bit layout per
 * ADR-003. This test suite locks that bit layout so a well-meaning
 * driver-side tweak can't drift the wire format without CI catching it.
 *
 * All tests run against the driver-side symbol names so the
 * pm30225v-side code gets exercised directly — the parity assertion
 * compares its output to an inline reference implementation mirroring
 * ADR-003, avoiding a cross-module dependency on the controller .c.
 */

#include "pm30225v_telemetry_tx.h"
#include "unity.h"

#include <stddef.h>
#include <stdint.h>
#include <string.h>

void setUp(void)    {}
void tearDown(void) {}

/* ---------- reference encoder mirroring ADR-003 ---------- */

static uint8_t ref_xor(const uint8_t *d, size_t n) {
    uint8_t a = 0U;
    for (size_t i = 0U; i < n; ++i) a ^= d[i];
    return a;
}

static void ref_build(uint16_t ibus, uint16_t spd, uint8_t out[6]) {
    out[0] = 0xAAU;
    out[1] = (uint8_t)((ibus >> 8) & 0xFFU);
    out[2] = (uint8_t)( ibus       & 0xFFU);
    out[3] = (uint8_t)((spd  >> 8) & 0xFFU);
    out[4] = (uint8_t)( spd        & 0xFFU);
    out[5] = ref_xor(&out[1], 4U);
}

static void assert_parity(uint16_t ibus, uint16_t spd) {
    uint8_t got[6]; uint8_t ref[6];
    pm30225v_telemetry_tx_build_frame(ibus, spd, got);
    ref_build(ibus, spd, ref);
    TEST_ASSERT_EQUAL_MEMORY(ref, got, 6);
}

/* ---------- frame structure ---------- */

static void test_frame_length_constant(void) {
    TEST_ASSERT_EQUAL_UINT(6U, PM30225V_TELEMETRY_FRAME_LEN);
}

static void test_frame_header_constant(void) {
    TEST_ASSERT_EQUAL_HEX8(0xAAU, PM30225V_TELEMETRY_HEADER_BYTE);
}

static void test_header_byte_is_AA(void) {
    uint8_t out[6] = {0};
    pm30225v_telemetry_tx_build_frame(0, 0, out);
    TEST_ASSERT_EQUAL_HEX8(0xAAU, out[0]);
}

static void test_ibus_big_endian(void) {
    uint8_t out[6] = {0};
    pm30225v_telemetry_tx_build_frame(0x1234U, 0U, out);
    TEST_ASSERT_EQUAL_HEX8(0x12U, out[1]);
    TEST_ASSERT_EQUAL_HEX8(0x34U, out[2]);
}

static void test_spd_big_endian(void) {
    uint8_t out[6] = {0};
    pm30225v_telemetry_tx_build_frame(0U, 0xBEEFU, out);
    TEST_ASSERT_EQUAL_HEX8(0xBEU, out[3]);
    TEST_ASSERT_EQUAL_HEX8(0xEFU, out[4]);
}

static void test_xor_checksum_matches_payload(void) {
    uint8_t out[6] = {0};
    pm30225v_telemetry_tx_build_frame(0x1234U, 0xBEEFU, out);
    /* XOR of bytes 1..4 inclusive — header NOT covered per ADR-003 so
     * the RX side can treat the header as a simple sync byte and still
     * detect a 1-bit flip inside the payload via the XOR. */
    uint8_t expected = (uint8_t)(out[1] ^ out[2] ^ out[3] ^ out[4]);
    TEST_ASSERT_EQUAL_HEX8(expected, out[5]);
}

/* ---------- bit-parity vs ADR-003 reference ---------- */

static void test_zero_payload_parity(void)             { assert_parity(0U, 0U); }
static void test_small_payload_parity(void)            { assert_parity(1U, 1U); }
static void test_max_u16_payload_parity(void)          { assert_parity(0xFFFFU, 0xFFFFU); }
static void test_mixed_nibbles_parity(void)            { assert_parity(0x0F0FU, 0xF0F0U); }
static void test_0x1234_0xBEEF_parity(void)            { assert_parity(0x1234U, 0xBEEFU); }
static void test_header_byte_collides_in_payload(void) { assert_parity(0xAAAAU, 0xAAAAU); }

/* ---------- API hygiene ---------- */

static void test_does_not_write_beyond_six_bytes(void) {
    /* Surround out[] with sentinel bytes; assert they're untouched.
     * Catches a future refactor that extended the frame length without
     * updating the FRAME_LEN constant. */
    uint8_t buf[10];
    memset(buf, 0x55U, sizeof(buf));
    pm30225v_telemetry_tx_build_frame(0xFFFFU, 0xFFFFU, &buf[2]);
    TEST_ASSERT_EQUAL_HEX8(0x55U, buf[0]);
    TEST_ASSERT_EQUAL_HEX8(0x55U, buf[1]);
    TEST_ASSERT_EQUAL_HEX8(0x55U, buf[8]);
    TEST_ASSERT_EQUAL_HEX8(0x55U, buf[9]);
}

static void test_xor_helper_sums_bytes(void) {
    uint8_t data[4] = {0x12U, 0x34U, 0xBEU, 0xEFU};
    TEST_ASSERT_EQUAL_HEX8(0x12U ^ 0x34U ^ 0xBEU ^ 0xEFU,
                           pm30225v_telemetry_xor(data, 4U));
}

static void test_xor_helper_handles_zero_length(void) {
    uint8_t data[1] = {0xFFU};
    TEST_ASSERT_EQUAL_HEX8(0U, pm30225v_telemetry_xor(data, 0U));
}

static void test_xor_helper_null_safe(void) {
    /* NULL-safety on this helper: several pure-logic modules in this
     * repo (ptalk, confidence, telemetry_packet) already opted in, and
     * pm30225v_telemetry_xor() shadows the controller's telemetry_xor
     * byte-for-byte — so matching that subset's NULL-guard behaviour
     * keeps the duplicated encoder consistent. Not every pure-logic
     * module is NULL-safe (e.g. hand_control_plan dereferences out_plan
     * unconditionally), so this test pins the contract for THIS helper
     * specifically rather than claiming a repo-wide invariant. Silent
     * no-op returning 0 is the least surprising behaviour when a future
     * refactor ever routes a NULL through here. */
    TEST_ASSERT_EQUAL_HEX8(0U, pm30225v_telemetry_xor(NULL, 4U));
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_frame_length_constant);
    RUN_TEST(test_frame_header_constant);
    RUN_TEST(test_header_byte_is_AA);
    RUN_TEST(test_ibus_big_endian);
    RUN_TEST(test_spd_big_endian);
    RUN_TEST(test_xor_checksum_matches_payload);
    RUN_TEST(test_zero_payload_parity);
    RUN_TEST(test_small_payload_parity);
    RUN_TEST(test_max_u16_payload_parity);
    RUN_TEST(test_mixed_nibbles_parity);
    RUN_TEST(test_0x1234_0xBEEF_parity);
    RUN_TEST(test_header_byte_collides_in_payload);
    RUN_TEST(test_does_not_write_beyond_six_bytes);
    RUN_TEST(test_xor_helper_sums_bytes);
    RUN_TEST(test_xor_helper_handles_zero_length);
    RUN_TEST(test_xor_helper_null_safe);
    return UNITY_END();
}
