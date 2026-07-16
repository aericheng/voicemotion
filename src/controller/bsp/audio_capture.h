/*
 * audio_capture.h — Mic-capture ring buffer on top of vendor I2S2/WM8978 DMA.
 *
 * Implements the SDD §6.1 contract:
 *   void   audio_capture_init(void);
 *   void   audio_capture_start(void);
 *   uint16_t audio_capture_stop(void);
 *   void   audio_capture_dma_callback(int16_t *half_buf, uint16_t len);
 *   void   audio_capture_get_last_second(int16_t *out_buf);
 *
 * Sits between the vendor BSP (`bsp_wm8978.c` from
 * vendor/PM32F407_pack/Projects/.../I2S/I2S_Audio/wm8978/) and the KWS
 * engine. The vendor APIs we use:
 *
 *   - wm8978_Init / wm8978_CfgAudioPath / wm8978_SetMicGain
 *   - I2S_GPIO_Config
 *   - I2Sx_Mode_Config (master clocks for the codec)
 *   - I2Sxext_Mode_Config (slave RX path)
 *   - I2Sxext_RX_DMA_Init (double-buffer DMA, cyclic, TC interrupt)
 *   - I2Sxext_Recorde_Start / I2Sxext_Recorde_Stop
 *   - I2S_DMA_RX_Callback (function pointer the vendor IRQ handler calls
 *     on every transfer-complete event)
 *
 * Lifecycle:
 *
 *   audio_capture_init()
 *     -> codec init (I²C), GPIO + I²S clocks set up, DMA armed, but
 *        Recorde_Start() not called yet — no samples flowing.
 *
 *   audio_capture_start()
 *     -> Recorde_Start() opens the DMA gate. Every 256 samples (~16 ms
 *        at 16 kHz) the I2Sxext_RX_DMA_STREAM_IRQFUN fires, which
 *        invokes I2S_DMA_RX_Callback (set to point at our internal
 *        thunk), which calls audio_capture_dma_callback().
 *
 *   audio_capture_dma_callback(half_buf, len)
 *     -> ISR-context. Copy samples into the 16k-sample ring buffer.
 *        Must be fast (~150 cycles for 256 samples on M4F).
 *
 *   audio_capture_stop()
 *     -> Recorde_Stop(). Returns number of samples in the ring.
 *
 *   audio_capture_get_last_second(out)
 *     -> Snapshot the most recent 16000 samples (1 second) into `out`.
 *        Caller's buffer must be 16000 int16_t. Safe to call after
 *        audio_capture_stop(), or live during recording: head and
 *        sample-count are latched into locals at the start of the
 *        call so the snapshot is internally consistent. The ring
 *        itself may still cycle during the memcpy, smearing up to
 *        one DMA chunk (256 samples / 16 ms) at the oldest end —
 *        acceptable for KWS, where keyword detection windows are
 *        wider than that.
 */
#ifndef AUDIO_CAPTURE_H
#define AUDIO_CAPTURE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Sample rate is fixed by the WM8978 / I²S2 clock tree configured at
 * boot. Exposed here so tests / the KWS engine can verify alignment.   */
#define AUDIO_CAPTURE_SAMPLE_RATE   16000U
#define AUDIO_CAPTURE_RING_SAMPLES  16000U  /* exactly one second        */

/* Vendor DMA double-buffer chunk. SDD §4 budgets g_i2s_dma_buf[2][256]
 * = 1 KB total. The TC interrupt fires once per chunk = 16 ms cadence. */
#define AUDIO_CAPTURE_DMA_CHUNK     256U

/* Status diagnostics — SDD §6.1 mandates void return on init/start, so
 * we record any setup failure into a static status word that callers
 * can poll via audio_capture_get_last_error() before trusting the
 * stream. The intended check pattern is:
 *
 *     audio_capture_init();
 *     if (audio_capture_get_last_error() != AUDIO_CAPTURE_OK) {
 *         // codec / I²C dead — abort or fall back to ADC mic path
 *     }
 *     audio_capture_start();
 */
typedef enum {
    AUDIO_CAPTURE_OK              = 0,
    AUDIO_CAPTURE_ERR_CODEC       = 1,   /* wm8978_Init returned non-zero
                                            (I²C ACK timeout, codec not
                                            powered, or PB8/PB9 conflict) */
} audio_capture_error_t;

/* --- Lifecycle ---------------------------------------------------------- */

/* Configure WM8978 (I²C path: MIC_LEFT_ON | ADC_ON, output disabled),
 * I²S2 + I²S2_EXT clocks (16 kHz), DMA double-buffer, and clear the
 * ring.
 *
 * Must be called at least once after boot and before
 * audio_capture_start(). Calling it again is safe — the ring + state
 * + last-error are reset, and the vendor I2Sxext_RX_DMA_Init re-inits
 * the DMA stream — but the call is not async-safe: don't re-init while
 * audio_capture_start() is active without stopping first.             */
void audio_capture_init(void);

/* Begin streaming samples into the ring. Returns immediately; samples
 * accumulate via DMA + ISR until audio_capture_stop().                  */
void audio_capture_start(void);

/* Stop the DMA stream. Returns the number of samples written into the
 * ring since init (capped at RING_SAMPLES — anything older was
 * overwritten by the cyclic ring).                                      */
uint16_t audio_capture_stop(void);

/* Snapshot the last AUDIO_CAPTURE_RING_SAMPLES samples (oldest first)
 * into `out_buf`. The buffer must hold at least RING_SAMPLES int16_t.
 *
 * If fewer than RING_SAMPLES have been captured, the leading portion
 * is zero-padded.                                                      */
void audio_capture_get_last_second(int16_t *out_buf);

/* Returns the last setup-time error captured by audio_capture_init().
 * Resets to AUDIO_CAPTURE_OK at every call to audio_capture_init().    */
audio_capture_error_t audio_capture_get_last_error(void);

/* --- ISR-side hook ------------------------------------------------------
 *
 * Called from the vendor I2Sxext_RX_DMA_STREAM IRQ handler via
 * I2S_DMA_RX_Callback. Application code should NOT call this directly.
 * Exposed only because the vendor BSP holds a function-pointer hook.
 *
 * `half_buf` points to the 256-sample DMA chunk that just completed.
 * `len` is always AUDIO_CAPTURE_DMA_CHUNK in normal operation; included
 * for forward compatibility with variable burst sizes.                  */
void audio_capture_dma_callback(int16_t *half_buf, uint16_t len);

#ifdef __cplusplus
}
#endif
#endif  /* AUDIO_CAPTURE_H */
