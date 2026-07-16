/*
 * test_ring_buffer.c — unit tests for the pure-logic audio ring buffer.
 * Contract: src/controller/logic/ring_buffer.h.
 *
 * Capacity kept small (16 samples) so overflow/wrap behaviour is trivial
 * to reason about. The 1-s @ 16 kHz production case is the same code
 * path with a larger storage array.
 */

#include "ring_buffer.h"
#include "unity.h"
#include <stdint.h>
#include <string.h>

#define CAP 16U

static ring_buffer_t rb;
static int16_t       storage[CAP];

void setUp(void) {
    memset(storage, 0x00, sizeof(storage));
    ring_buffer_init(&rb, storage, CAP);
}
void tearDown(void) {}

/* ---------- init / reset ---------- */

static void test_init_has_zero_counters(void) {
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_total_written(&rb));
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_available(&rb));
}

static void test_reset_clears_counters_after_writes(void) {
    const int16_t src[4] = {1, 2, 3, 4};
    ring_buffer_write(&rb, src, 4U);
    TEST_ASSERT_EQUAL_size_t(4U, ring_buffer_total_written(&rb));
    ring_buffer_reset(&rb);
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_total_written(&rb));
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_available(&rb));
}

/* ---------- basic write + read_last ---------- */

static void test_read_last_on_empty_returns_zero(void) {
    int16_t dst[4];
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_read_last(&rb, dst, 4U));
}

static void test_read_last_zero_samples_returns_zero(void) {
    const int16_t src[4] = {1, 2, 3, 4};
    int16_t dst[4];
    ring_buffer_write(&rb, src, 4U);
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_read_last(&rb, dst, 0U));
}

static void test_small_write_read_exact(void) {
    const int16_t src[4] = {10, 20, 30, 40};
    int16_t dst[4] = {0};
    ring_buffer_write(&rb, src, 4U);
    TEST_ASSERT_EQUAL_size_t(4U, ring_buffer_available(&rb));
    TEST_ASSERT_EQUAL_size_t(4U, ring_buffer_read_last(&rb, dst, 4U));
    TEST_ASSERT_EQUAL_INT16_ARRAY(src, dst, 4);
}

static void test_read_last_fewer_than_written(void) {
    /* written = {10,20,30,40,50}; read_last(3) -> {30,40,50}. */
    const int16_t src[5] = {10, 20, 30, 40, 50};
    const int16_t expected[3] = {30, 40, 50};
    int16_t dst[3] = {0};
    ring_buffer_write(&rb, src, 5U);
    TEST_ASSERT_EQUAL_size_t(3U, ring_buffer_read_last(&rb, dst, 3U));
    TEST_ASSERT_EQUAL_INT16_ARRAY(expected, dst, 3);
}

static void test_read_last_more_than_written_returns_available(void) {
    const int16_t src[3] = {7, 8, 9};
    int16_t dst[10] = {0};
    ring_buffer_write(&rb, src, 3U);
    TEST_ASSERT_EQUAL_size_t(3U, ring_buffer_read_last(&rb, dst, 10U));
    TEST_ASSERT_EQUAL_INT16_ARRAY(src, dst, 3);
}

/* ---------- overflow / wrap-around chronology ---------- */

static void test_write_exactly_capacity_then_read_all(void) {
    int16_t src[CAP];
    int16_t dst[CAP] = {0};
    for (size_t i = 0; i < CAP; ++i) { src[i] = (int16_t)(100 + i); }
    ring_buffer_write(&rb, src, CAP);
    TEST_ASSERT_EQUAL_size_t(CAP, ring_buffer_total_written(&rb));
    TEST_ASSERT_EQUAL_size_t(CAP, ring_buffer_available(&rb));
    TEST_ASSERT_EQUAL_size_t(CAP, ring_buffer_read_last(&rb, dst, CAP));
    TEST_ASSERT_EQUAL_INT16_ARRAY(src, dst, (int)CAP);
}

static void test_overflow_keeps_newest_samples(void) {
    /* Write 2*CAP samples monotonically increasing. After overflow the
     * ring must contain samples [CAP .. 2*CAP-1] in chronological order. */
    int16_t src[2 * CAP];
    int16_t dst[CAP] = {0};
    for (size_t i = 0; i < 2U * CAP; ++i) { src[i] = (int16_t)i; }
    ring_buffer_write(&rb, src, 2U * CAP);
    TEST_ASSERT_EQUAL_size_t(2U * CAP, ring_buffer_total_written(&rb));
    TEST_ASSERT_EQUAL_size_t(CAP,       ring_buffer_available(&rb));
    TEST_ASSERT_EQUAL_size_t(CAP, ring_buffer_read_last(&rb, dst, CAP));
    for (size_t i = 0; i < CAP; ++i) {
        TEST_ASSERT_EQUAL_INT16((int16_t)(CAP + i), dst[i]);
    }
}

static void test_partial_overflow_chronology(void) {
    /* Write CAP + 3 samples. Last 3 slots of write overwrite the first 3
     * of the initial fill. read_last(CAP) should return samples
     * [3, 4, ..., CAP+2] in order. */
    int16_t src[CAP + 3U];
    int16_t dst[CAP] = {0};
    for (size_t i = 0; i < CAP + 3U; ++i) { src[i] = (int16_t)(i + 1); }
    ring_buffer_write(&rb, src, CAP + 3U);
    TEST_ASSERT_EQUAL_size_t(CAP, ring_buffer_read_last(&rb, dst, CAP));
    for (size_t i = 0; i < CAP; ++i) {
        TEST_ASSERT_EQUAL_INT16((int16_t)(i + 4U), dst[i]); /* 4..CAP+3 */
    }
}

static void test_read_last_k_after_overflow(void) {
    int16_t src[2 * CAP];
    int16_t dst[4] = {0};
    for (size_t i = 0; i < 2U * CAP; ++i) { src[i] = (int16_t)(200 + i); }
    ring_buffer_write(&rb, src, 2U * CAP);
    /* last 4 samples written are src[2*CAP-4 .. 2*CAP-1] */
    TEST_ASSERT_EQUAL_size_t(4U, ring_buffer_read_last(&rb, dst, 4U));
    for (size_t i = 0; i < 4U; ++i) {
        TEST_ASSERT_EQUAL_INT16((int16_t)(200 + (2U * CAP - 4U) + i), dst[i]);
    }
}

/* ---------- interleaved writes preserve chronological order ---------- */

static void test_multiple_writes_are_appended_in_order(void) {
    const int16_t a[3] = {1, 2, 3};
    const int16_t b[2] = {4, 5};
    const int16_t c[4] = {6, 7, 8, 9};
    const int16_t expected[9] = {1, 2, 3, 4, 5, 6, 7, 8, 9};
    int16_t dst[9] = {0};
    ring_buffer_write(&rb, a, 3U);
    ring_buffer_write(&rb, b, 2U);
    ring_buffer_write(&rb, c, 4U);
    TEST_ASSERT_EQUAL_size_t(9U, ring_buffer_total_written(&rb));
    TEST_ASSERT_EQUAL_size_t(9U, ring_buffer_read_last(&rb, dst, 9U));
    TEST_ASSERT_EQUAL_INT16_ARRAY(expected, dst, 9);
}

static void test_total_written_restarts_at_zero_after_reset(void) {
    const int16_t src[4] = {1, 2, 3, 4};
    ring_buffer_write(&rb, src, 4U);
    ring_buffer_write(&rb, src, 4U);
    TEST_ASSERT_EQUAL_size_t(8U, ring_buffer_total_written(&rb));
    ring_buffer_reset(&rb);
    ring_buffer_write(&rb, src, 4U);
    TEST_ASSERT_EQUAL_size_t(4U, ring_buffer_total_written(&rb));
}

/* ---------- NULL-rb safety: every API must no-op, not crash ---------- */

static void test_null_rb_pointer_all_apis_are_safe_no_ops(void) {
    int16_t sample = 42;
    int16_t out[4] = {0};

    /* These calls must not dereference the NULL control-block. */
    ring_buffer_init(NULL, &sample, 1U);
    ring_buffer_reset(NULL);
    ring_buffer_write(NULL, &sample, 1U);

    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_read_last(NULL, out, 4U));
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_available(NULL));
    TEST_ASSERT_EQUAL_size_t(0U, ring_buffer_total_written(NULL));
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_init_has_zero_counters);
    RUN_TEST(test_reset_clears_counters_after_writes);
    RUN_TEST(test_read_last_on_empty_returns_zero);
    RUN_TEST(test_read_last_zero_samples_returns_zero);
    RUN_TEST(test_small_write_read_exact);
    RUN_TEST(test_read_last_fewer_than_written);
    RUN_TEST(test_read_last_more_than_written_returns_available);
    RUN_TEST(test_write_exactly_capacity_then_read_all);
    RUN_TEST(test_overflow_keeps_newest_samples);
    RUN_TEST(test_partial_overflow_chronology);
    RUN_TEST(test_read_last_k_after_overflow);
    RUN_TEST(test_multiple_writes_are_appended_in_order);
    RUN_TEST(test_total_written_restarts_at_zero_after_reset);
    RUN_TEST(test_null_rb_pointer_all_apis_are_safe_no_ops);
    return UNITY_END();
}
