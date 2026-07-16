/*
 * ring_buffer.h — single-producer/single-consumer audio ring buffer for
 * VoiceMotion's WM8978 I²S2 DMA capture path.
 *
 * Contract: docs/06_firmware/SDD_VoiceMotion.md §6.1 (audio_capture).
 *
 * Pure C, no hardware includes — host-testable from tests/.
 *
 * Intended wiring on target (target-only concern, not enforced here):
 *     producer = DMA half/full transfer ISR -> ring_buffer_write()
 *     consumer = PTT state machine on SW1 release -> ring_buffer_read_last()
 *
 * Semantics:
 *  - Capacity is in samples (int16_t), chosen by caller. 16 kHz audio
 *    over 1 s = 16000 samples; SDD sizes the actual on-target storage
 *    at 16384 (2^14) to fit DMA double-buffer alignment.
 *  - Writes always succeed; when the write index wraps past capacity,
 *    the oldest samples are silently overwritten. This matches the
 *    "keep the last 1 s" requirement of ADR-007 (fixed-window KWS).
 *  - Reads never mutate storage. read_last(n) copies the most recent
 *    min(n, available) samples in chronological order (oldest-copied
 *    sample first, newest-written sample last).
 *  - `total_written` is a cumulative counter that is NOT wrapped; the
 *    caller can subtract snapshots to measure interval throughput.
 *    Use ring_buffer_reset() to zero it.
 *
 * Thread-safety caveat: this module is written for single-producer /
 * single-consumer use where the consumer reads only while the producer
 * is quiesced (PTT releases SW1 -> stop DMA -> read). It does NOT
 * implement locking. A concurrent write during read_last() can produce
 * a torn frame — that condition must be prevented by the caller.
 */

#ifndef VM_RING_BUFFER_H
#define VM_RING_BUFFER_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    int16_t *buf;
    size_t   capacity;
    size_t   write_idx;       /* next write position, 0..capacity-1 */
    size_t   total_written;   /* cumulative count since init/reset */
} ring_buffer_t;

/* Preconditions:
 *   - `rb` non-NULL (caller-owned control block)
 *   - `storage` non-NULL, points to at least `capacity` int16_t slots
 *   - `capacity` > 0
 * If any precondition is violated, write() and read_last() become silent
 * no-ops — we prefer degraded-mode over crash on misconfiguration. */
void    ring_buffer_init(ring_buffer_t *rb, int16_t *storage, size_t capacity);
void    ring_buffer_reset(ring_buffer_t *rb);
void    ring_buffer_write(ring_buffer_t *rb, const int16_t *src, size_t n);
size_t  ring_buffer_read_last(const ring_buffer_t *rb, int16_t *dst, size_t n);
size_t  ring_buffer_total_written(const ring_buffer_t *rb);
size_t  ring_buffer_available(const ring_buffer_t *rb);

#endif /* VM_RING_BUFFER_H */
