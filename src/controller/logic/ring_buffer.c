/*
 * ring_buffer.c — single-producer / single-consumer audio ring buffer.
 * Contract: ring_buffer.h.
 *
 * Storage and capacity are caller-provided so the same code runs with
 * 16 sample test fixtures on host gcc and with 16384 sample DMA buffers
 * on the PM32F407 target.
 *
 * Every public API begins with a NULL-pointer check on `rb` BEFORE any
 * field access so a caller passing a NULL control-block pointer sees
 * the documented silent no-op rather than a crash. This follows the
 * degraded-mode guarantee in ring_buffer.h.
 */

#include "ring_buffer.h"

void ring_buffer_init(ring_buffer_t *rb, int16_t *storage, size_t capacity) {
    if (rb == NULL) {
        return;
    }
    rb->buf           = storage;
    rb->capacity      = capacity;
    rb->write_idx     = 0U;
    rb->total_written = 0U;
}

void ring_buffer_reset(ring_buffer_t *rb) {
    if (rb == NULL) {
        return;
    }
    rb->write_idx     = 0U;
    rb->total_written = 0U;
}

void ring_buffer_write(ring_buffer_t *rb, const int16_t *src, size_t n) {
    if (rb == NULL || rb->buf == NULL || rb->capacity == 0U ||
        src == NULL || n == 0U) {
        return;
    }
    for (size_t i = 0U; i < n; ++i) {
        rb->buf[rb->write_idx] = src[i];
        rb->write_idx++;
        if (rb->write_idx >= rb->capacity) {
            rb->write_idx = 0U;
        }
    }
    rb->total_written += n;
}

size_t ring_buffer_available(const ring_buffer_t *rb) {
    if (rb == NULL) {
        return 0U;
    }
    return (rb->total_written < rb->capacity) ? rb->total_written : rb->capacity;
}

size_t ring_buffer_read_last(const ring_buffer_t *rb, int16_t *dst, size_t n) {
    if (rb == NULL || rb->buf == NULL || rb->capacity == 0U || dst == NULL) {
        return 0U;
    }
    const size_t avail   = ring_buffer_available(rb);
    const size_t to_copy = (n < avail) ? n : avail;
    if (to_copy == 0U) {
        return 0U;
    }
    /* Newest sample lives at (write_idx - 1) mod capacity.
     * We want `to_copy` samples ending at that position, chronological. */
    const size_t start = (rb->write_idx + rb->capacity - to_copy) % rb->capacity;
    for (size_t i = 0U; i < to_copy; ++i) {
        dst[i] = rb->buf[(start + i) % rb->capacity];
    }
    return to_copy;
}

size_t ring_buffer_total_written(const ring_buffer_t *rb) {
    if (rb == NULL) {
        return 0U;
    }
    return rb->total_written;
}
