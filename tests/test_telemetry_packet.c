/*
 * test_telemetry_packet.c — unit tests for
 * src/controller/logic/telemetry_packet.{c,h}.
 *
 * Contract lives in docs/06_firmware/ADR.md §ADR-003 (PM30225V → PM32F407
 * single-way UART telemetry). Expected values are derived from the ADR text,
 * not copied out of the implementation.
 */

#include "telemetry_packet.h"
#include "unity.h"
#include <stdint.h>
#include <string.h>

void setUp(void)    {}
void tearDown(void) {}

/* ------- telemetry_xor ------- */

static void test_xor_empty_buffer_is_zero(void) {
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(NULL, 0U));
}

static void test_xor_null_buffer_with_nonzero_len_is_zero(void) {
    /* Header contract: NULL-safe regardless of len. A caller who
     * somehow hands us NULL with len > 0 must NOT be given an OOB
     * read; must get 0 back and leave the caller's state untouched. */
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(NULL, 1U));
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(NULL, 4U));
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(NULL, (size_t)-1));
}

static void test_xor_zero_vector_is_zero(void) {
    const uint8_t buf[4] = {0x00U, 0x00U, 0x00U, 0x00U};
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(buf, sizeof(buf)));
}

static void test_xor_known_vector(void) {
    /* 0x12 ^ 0x34 = 0x26;  ^0x56 = 0x70;  ^0x78 = 0x08. */
    const uint8_t buf[4] = {0x12U, 0x34U, 0x56U, 0x78U};
    TEST_ASSERT_EQUAL_UINT8(0x08U, telemetry_xor(buf, sizeof(buf)));
}

static void test_xor_four_identical_bytes_is_zero(void) {
    /* Even count of identical bytes cancel to 0 under XOR. */
    const uint8_t buf[4] = {0xFFU, 0xFFU, 0xFFU, 0xFFU};
    TEST_ASSERT_EQUAL_UINT8(0x00U, telemetry_xor(buf, sizeof(buf)));
}

/* ------- telemetry_build_frame ------- */

static void test_frame_starts_with_header_byte(void) {
    uint8_t pkt[TELEMETRY_FRAME_LEN];
    memset(pkt, 0, sizeof(pkt));
    telemetry_build_frame(0x0000U, 0x0000U, pkt);
    TEST_ASSERT_EQUAL_UINT8(TELEMETRY_HEADER_BYTE, pkt[0]);
    TEST_ASSERT_EQUAL_UINT8(0xAAU, pkt[0]);
}

static void test_frame_zero_payload_matches_adr(void) {
    uint8_t pkt[TELEMETRY_FRAME_LEN];
    const uint8_t expected[TELEMETRY_FRAME_LEN] = {0xAAU, 0x00U, 0x00U, 0x00U, 0x00U, 0x00U};
    memset(pkt, 0x5AU, sizeof(pkt));
    telemetry_build_frame(0x0000U, 0x0000U, pkt);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, pkt, TELEMETRY_FRAME_LEN);
}

static void test_frame_known_vector(void) {
    /* ibus=0x1234, spd=0x5678 → payload {0x12, 0x34, 0x56, 0x78}, XOR = 0x08. */
    uint8_t pkt[TELEMETRY_FRAME_LEN];
    const uint8_t expected[TELEMETRY_FRAME_LEN] = {0xAAU, 0x12U, 0x34U, 0x56U, 0x78U, 0x08U};
    telemetry_build_frame(0x1234U, 0x5678U, pkt);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, pkt, TELEMETRY_FRAME_LEN);
}

static void test_frame_max_values(void) {
    /* ibus=0xFFFF, spd=0xFFFF → payload {0xFF,0xFF,0xFF,0xFF}, XOR = 0x00. */
    uint8_t pkt[TELEMETRY_FRAME_LEN];
    const uint8_t expected[TELEMETRY_FRAME_LEN] = {0xAAU, 0xFFU, 0xFFU, 0xFFU, 0xFFU, 0x00U};
    telemetry_build_frame(0xFFFFU, 0xFFFFU, pkt);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, pkt, TELEMETRY_FRAME_LEN);
}

static void test_frame_byte_order_big_endian(void) {
    /* ADR says MSB first. ibus=0xABCD must land as pkt[1]=0xAB, pkt[2]=0xCD. */
    uint8_t pkt[TELEMETRY_FRAME_LEN];
    telemetry_build_frame(0xABCDU, 0x1234U, pkt);
    TEST_ASSERT_EQUAL_UINT8(0xABU, pkt[1]);
    TEST_ASSERT_EQUAL_UINT8(0xCDU, pkt[2]);
    TEST_ASSERT_EQUAL_UINT8(0x12U, pkt[3]);
    TEST_ASSERT_EQUAL_UINT8(0x34U, pkt[4]);
}

static void test_checksum_flips_on_single_bit_payload_change(void) {
    uint8_t a[TELEMETRY_FRAME_LEN];
    uint8_t b[TELEMETRY_FRAME_LEN];
    telemetry_build_frame(0x1234U, 0x5678U, a);
    telemetry_build_frame(0x1234U ^ 0x0001U, 0x5678U, b);
    TEST_ASSERT_NOT_EQUAL_UINT8(a[TELEMETRY_FRAME_LEN - 1U],
                                b[TELEMETRY_FRAME_LEN - 1U]);
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_xor_empty_buffer_is_zero);
    RUN_TEST(test_xor_null_buffer_with_nonzero_len_is_zero);
    RUN_TEST(test_xor_zero_vector_is_zero);
    RUN_TEST(test_xor_known_vector);
    RUN_TEST(test_xor_four_identical_bytes_is_zero);
    RUN_TEST(test_frame_starts_with_header_byte);
    RUN_TEST(test_frame_zero_payload_matches_adr);
    RUN_TEST(test_frame_known_vector);
    RUN_TEST(test_frame_max_values);
    RUN_TEST(test_frame_byte_order_big_endian);
    RUN_TEST(test_checksum_flips_on_single_bit_payload_change);
    return UNITY_END();
}
