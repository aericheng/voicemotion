/*
 * mfcc.h — On-device MFCC feature extraction for VoiceMotion KWS.
 *
 * Mirror of `src/ml/voicemotion_kws/mfcc.py`. The Python reference is the
 * authoritative algorithm; any change here must keep the output bit-identical
 * (within float32 rounding) to `compute_mfcc(y)` in mfcc.py — otherwise the
 * model trained against Python features will see out-of-distribution input
 * and accuracy collapses.
 *
 * Pipeline (per SDD §9.2):
 *   PCM (16 kHz mono float32, length 16000)
 *     -> pre-emphasis (alpha = 0.97), applied on-the-fly per sample
 *     -> 49 frames at offsets 0, 320, 640 ... For each frame, read
 *        N_FFT = 512 audio samples, multiply by a Hamming window of
 *        length 400 centre-padded to 512 (i.e. window is zero on the
 *        first and last 56 samples). This matches librosa.stft's
 *        default behaviour when win_length < n_fft.
 *     -> rFFT (CMSIS-DSP arm_rfft_fast_f32)
 *     -> power spectrum |X|^2 (257 bins)
 *     -> mel filterbank (40 bands, HTK scale, NO area normalisation)
 *     -> natural log (floor 1e-6)
 *     -> DCT type-II ortho-norm (= librosa default)
 *     -> per-utterance CMVN (mean+var normalise each of 40 coeff rows)
 *     -> float32 MFCC[40][49], values roughly in [-4, +4]
 *
 * Caller responsibility:
 *   - Provide 16000 float32 samples in [-1.0, 1.0]
 *   - Call mfcc_init() once before the first mfcc_compute()
 *   - Provide an output buffer of size MFCC_N_MFCC * MFCC_N_FRAMES floats
 *
 * Validation against the Python reference:
 *   Algorithm-level: wip/mfcc_c_port/numpy_mirror_test.py rebuilds the
 *   pipeline in pure numpy (no librosa) following mfcc.c step-for-step
 *   and compares to the Phase 6 goldens at
 *   tests/python/fixtures/goldens/. Currently passes with max abs diff
 *   ~0.0015 (within 5e-3 tolerance). Two bugs were caught and fixed
 *   during this validation — see wip/mfcc_c_port/README.md "Bugs caught
 *   during validation".
 *
 *   Numerical precision: still pending. Compile mfcc.c on host (e.g.
 *   with kissfft as an x86 substitute for arm_rfft_fast_f32), run on
 *   the same inputs, compare to goldens. Expected ≤ ~1e-4 absolute
 *   drift (M4F float32 vs librosa float64).
 */
#ifndef MFCC_H
#define MFCC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* --- Configuration constants — MUST match voicemotion_kws/config.py --- */

#define MFCC_SAMPLE_RATE     16000
#define MFCC_N_SAMPLES       16000      /* SAMPLE_RATE * 1 second           */
#define MFCC_FRAME_LEN       400        /* 25 ms * 16 kHz                   */
#define MFCC_HOP_LEN         320        /* 20 ms * 16 kHz                   */
#define MFCC_N_FFT           512        /* zero-padded from FRAME_LEN       */
#define MFCC_N_BINS          (MFCC_N_FFT / 2 + 1)   /* 257                  */
#define MFCC_N_MELS          40
#define MFCC_N_MFCC          40         /* keep all DCT coefficients        */
#define MFCC_N_FRAMES        49         /* 1 + (16000 - 400) / 320          */

#define MFCC_F_MIN_HZ        0.0f
#define MFCC_F_MAX_HZ        8000.0f    /* Nyquist at 16 kHz                */
#define MFCC_PRE_EMPHASIS    0.97f
#define MFCC_LOG_FLOOR       1e-6f      /* matches np.maximum(..., 1e-6)    */

/* --- Output type ---------------------------------------------------------
 *
 * Row-major float32 [N_MFCC][N_FRAMES] = [40][49]. Identical layout to
 * Python's compute_mfcc() return value, which the model expects reshaped
 * to (40, 49, 1).
 */
typedef float mfcc_features_t[MFCC_N_MFCC][MFCC_N_FRAMES];

/* --- API ----------------------------------------------------------------- */

/* Compute Hamming window, mel filterbank weights, and DCT-II cosine table.
 * Idempotent. Call once after boot, before the first inference.            */
void mfcc_init(void);

/* Diagnostic: number of non-zero mel-filterbank weights actually used.
 *
 * For our 40-band HTK config between 0 and 8000 Hz with N_FFT=512, the
 * actual count is roughly 510 — comfortably under the 768 ceiling
 * defined by MFCC_MEL_FB_MAX_WEIGHTS in mfcc.c. If a future config
 * change pushes this to within a few entries of the ceiling, bump the
 * ceiling rather than waiting for the (deliberate, hard-trap) overflow
 * to fire.
 *
 * Returns 0 before mfcc_init() has run.                                */
int mfcc_mel_weights_used(void);

/* Run the full PCM -> MFCC pipeline.
 *
 * @param audio_in   pointer to MFCC_N_SAMPLES float32 samples in [-1, +1]
 * @param mfcc_out   destination [40][49] feature matrix (CMVN'd)
 *
 * Stack usage: ~5 KB (frame_buf 2 KB, fft_buf 2 KB, power 1 KB,
 * log_mel 160 B). Caller must ensure the calling thread has sufficient
 * stack — SDD §4 budgets 8 KB main-thread stack which leaves ~3 KB
 * headroom for the call frame above mfcc_compute().
 *
 * Side-effect free w.r.t. `audio_in`. Pre-emphasis is computed
 * per-sample inside the framing loop, no intermediate copy of the
 * full audio buffer.
 *
 * Not safe to call from interrupt context (uses ~5 KB stack and the
 * shared CMSIS-DSP rFFT instance is non-reentrant).
 */
void mfcc_compute(const float *audio_in, mfcc_features_t mfcc_out);

/* Convenience: same pipeline but takes signed-16-bit PCM directly.
 *
 * Equivalent to:
 *     float buf[MFCC_N_SAMPLES];
 *     for (i ...) buf[i] = pcm_in[i] * (1.0f / 32768.0f);
 *     mfcc_compute(buf, mfcc_out);
 *
 * but folds the int16 -> float scaling into the per-sample read inside
 * the framing loop, saving the 64 KB float intermediate that the audio
 * path would otherwise need (audio_capture's ring is int16 and the
 * KWS engine just wants the MFCC). Keeps SRAM use flat — significant
 * given audio_demo already burns 75 KB of the 192 KB budget.
 *
 * Numerically identical to `mfcc_compute(buf, mfcc_out)` with the
 * `buf[i] = pcm_in[i] / 32768.0f` cast above. The float scaling is
 * exact for any int16 (no rounding — 1/32768 is a power of two).      */
void mfcc_compute_i16(const int16_t *pcm_in, mfcc_features_t mfcc_out);

#ifdef __cplusplus
}
#endif
#endif  /* MFCC_H */
