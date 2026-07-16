/*
 * mfcc.c — Float32 MFCC feature extraction, line-for-line port of
 *          src/ml/voicemotion_kws/mfcc.py.
 *
 * FFT engine: CMSIS-DSP arm_rfft_fast_f32. Vendor PM32F407 pack ships
 * CMSIS-DSP under Libraries/CMSIS/. If it is not on the include path,
 * point the project's Makefile at vendor/PM32F407_pack/Libraries/CMSIS/
 * (DSP/Include + DSP/Source/{TransformFunctions, CommonTables}).
 *
 * The numerical chain mirrors librosa exactly:
 *   - Hamming window: w[n] = 0.54 - 0.46 * cos(2π n / N)   (periodic,
 *                     fftbins=True). NOT the symmetric numpy.hamming
 *                     variant which divides by N-1.
 *   - HTK mel scale:  mel = 2595 * log10(1 + f / 700)
 *   - Mel filterbank: triangular, NO area normalisation (librosa norm=None)
 *   - DCT type-II:    ortho-normalised
 *                     y[k] = c[k] * Σₙ x[n] · cos(π k (2n+1) / 2N)
 *                     c[0] = sqrt(1/N), c[k>0] = sqrt(2/N)
 *   - CMVN:           per coefficient row, (x - μ) / (σ + 1e-8)
 */

#include "mfcc.h"

#include <math.h>
#include <string.h>

#include "arm_math.h"           /* CMSIS-DSP — provides arm_rfft_fast_f32 */

/* M_PI is a POSIX extension, not in C99/C11 standard <math.h>. newlib
 * (and arm-none-eabi-gcc by extension) doesn't define it by default.
 * We provide a local fallback at single-precision so the float casts
 * downstream don't promote to double in release builds.              */
#ifndef M_PI
#define M_PI 3.14159265358979323846f
#endif

/* --- Static state initialised once by mfcc_init() ----------------------- */

static int   s_initialised = 0;

static float s_hamming[MFCC_FRAME_LEN];

/* Sparse mel filterbank — for each of the 40 mel bands we store:
 *   bin_start[m]      first FFT bin with non-zero weight
 *   bin_count[m]      how many consecutive bins this band covers
 *   weight_offset[m]  index into the flat weights[] array
 * The peak triangular weight is 1.0 (matches librosa norm=None / HTK).
 *
 * MAX_WEIGHTS upper-bounds the total non-zero entries. For a 40-band HTK
 * mel filterbank with N_FFT=512 between 0–8000 Hz, the actual count is
 * ≈ 510 — high-frequency bands span more bins. We pick a safe ceiling so
 * the static allocation is deterministic.                                  */
#define MFCC_MEL_FB_MAX_WEIGHTS  768

static uint16_t s_mel_bin_start [MFCC_N_MELS];
static uint16_t s_mel_bin_count [MFCC_N_MELS];
static uint16_t s_mel_offset    [MFCC_N_MELS];
static float    s_mel_weights   [MFCC_MEL_FB_MAX_WEIGHTS];
static int      s_mel_total_weights = 0;

/* DCT type-II ortho-norm cosine table — 40 × 40 = 6.4 KB.
 * dct_table[k][m] = c[k] · cos(π k (2m+1) / (2 N_MELS))                    */
static float s_dct_table[MFCC_N_MFCC][MFCC_N_MELS];

/* CMSIS-DSP rFFT instance (~20 B). One-time setup in mfcc_init().          */
static arm_rfft_fast_instance_f32 s_rfft;


/* --- Helpers ------------------------------------------------------------ */

/* HTK mel scale (matches librosa htk=True). */
static inline float hz_to_mel_htk(float hz) {
    return 2595.0f * log10f(1.0f + hz / 700.0f);
}

static inline float mel_to_hz_htk(float mel) {
    return 700.0f * (powf(10.0f, mel / 2595.0f) - 1.0f);
}


static void init_hamming_window(void) {
    /* Periodic Hamming (denominator N, not N-1). Matches librosa.stft's
     * `scipy.signal.get_window('hamming', win_length, fftbins=True)` —
     * which is what voicemotion_kws/mfcc.py and the goldens use. The
     * symmetric (N-1) variant from numpy.hamming() is for time-domain
     * signal-processing use and is wrong for STFT analysis: it makes
     * spectral leakage on tonal signals diverge by ~8 in FFT magnitude,
     * which cascades into max ~5 absolute MFCC error per cell.        */
    const float denom = (float)MFCC_FRAME_LEN;
    for (int n = 0; n < MFCC_FRAME_LEN; n++) {
        s_hamming[n] = 0.54f - 0.46f * cosf(2.0f * (float)M_PI * (float)n / denom);
    }
}


static void init_mel_filterbank(void) {
    /* Compute n_mels + 2 boundary points in mel space, evenly spaced
     * between hz_to_mel(F_MIN) and hz_to_mel(F_MAX). Each mel band m is
     * a triangle from boundary[m] to boundary[m+1] (peak) to boundary[m+2]. */
    float boundaries_hz[MFCC_N_MELS + 2];
    {
        const float mel_min = hz_to_mel_htk(MFCC_F_MIN_HZ);
        const float mel_max = hz_to_mel_htk(MFCC_F_MAX_HZ);
        const float mel_step = (mel_max - mel_min) / (float)(MFCC_N_MELS + 1);
        for (int m = 0; m < MFCC_N_MELS + 2; m++) {
            boundaries_hz[m] = mel_to_hz_htk(mel_min + (float)m * mel_step);
        }
    }

    const float bin_to_hz = (float)MFCC_SAMPLE_RATE / (float)MFCC_N_FFT;

    int weight_idx = 0;
    for (int m = 0; m < MFCC_N_MELS; m++) {
        const float f_low    = boundaries_hz[m];
        const float f_center = boundaries_hz[m + 1];
        const float f_high   = boundaries_hz[m + 2];

        /* Find FFT bin range where this triangle is non-zero.              */
        int k_first = MFCC_N_BINS;
        int k_last  = -1;
        for (int k = 0; k < MFCC_N_BINS; k++) {
            const float f = (float)k * bin_to_hz;
            if (f > f_low && f < f_high) {
                if (k < k_first) k_first = k;
                k_last = k;
            }
        }

        if (k_last < k_first) {
            /* Edge case: band lies entirely between two FFT bins. Should
             * not happen for our config but keep the implementation safe. */
            s_mel_bin_start[m] = 0;
            s_mel_bin_count[m] = 0;
            s_mel_offset[m]    = (uint16_t)weight_idx;
            continue;
        }

        const int count = k_last - k_first + 1;
        s_mel_bin_start[m] = (uint16_t)k_first;
        s_mel_bin_count[m] = (uint16_t)count;
        s_mel_offset[m]    = (uint16_t)weight_idx;

        /* Triangular weights, peak = 1.0 (norm=None).                       */
        for (int k = k_first; k <= k_last; k++) {
            const float f = (float)k * bin_to_hz;
            float w;
            if (f <= f_center) {
                w = (f - f_low) / (f_center - f_low);
            } else {
                w = (f_high - f) / (f_high - f_center);
            }
            if (w < 0.0f) w = 0.0f;
            if (weight_idx >= MFCC_MEL_FB_MAX_WEIGHTS) {
                /* Will not happen with our config (~510 weights total) but
                 * trip a hard failure rather than silently overflow.        */
                while (1) { /* trap */ }
            }
            s_mel_weights[weight_idx++] = w;
        }
    }
    s_mel_total_weights = weight_idx;
}


static void init_dct_table(void) {
    /* DCT type-II ortho-norm. scipy.fft.dct(..., type=2, norm='ortho') is
     * librosa's default, and that's what librosa.feature.mfcc uses.        */
    const float c0 = sqrtf(1.0f / (float)MFCC_N_MELS);
    const float ck = sqrtf(2.0f / (float)MFCC_N_MELS);

    for (int k = 0; k < MFCC_N_MFCC; k++) {
        const float scale = (k == 0) ? c0 : ck;
        for (int m = 0; m < MFCC_N_MELS; m++) {
            const float angle =
                (float)M_PI * (float)k * (2.0f * (float)m + 1.0f) /
                (2.0f * (float)MFCC_N_MELS);
            s_dct_table[k][m] = scale * cosf(angle);
        }
    }
}


/* --- Public API --------------------------------------------------------- */

int mfcc_mel_weights_used(void) {
    return s_mel_total_weights;
}


void mfcc_init(void) {
    if (s_initialised) return;

    init_hamming_window();
    init_mel_filterbank();
    init_dct_table();

    /* CMSIS-DSP rFFT — must succeed (PM32F407 has FPU and CMSIS-DSP
     * supports any radix-2 length up to 4096).                              */
    arm_rfft_fast_init_f32(&s_rfft, MFCC_N_FFT);

    s_initialised = 1;
}


void mfcc_compute(const float *audio_in, mfcc_features_t mfcc_out) {
    /* Per-frame scratch on the stack (~5 KB total).                         */
    float frame_buf[MFCC_N_FFT];          /* windowed + zero-padded         */
    float fft_buf  [MFCC_N_FFT];          /* arm_rfft_fast_f32 output       */
    float power    [MFCC_N_BINS];
    float log_mel  [MFCC_N_MELS];

    /* librosa.stft (which the goldens use) pads the win_length=400
     * window up to N_FFT=512 by centring, then reads N_FFT audio
     * samples per frame and multiplies by the centred window. The
     * effective audio coverage per frame is therefore
     *
     *     [offset + WIN_PAD : offset + WIN_PAD + FRAME_LEN)
     *
     * shifted by WIN_PAD=56 samples relative to a "naïve" read of just
     * FRAME_LEN samples starting at offset. Doing it the naïve way
     * leaks ~0.6 in spectral magnitude on tonal signals which cascades
     * into max ~5 absolute MFCC error per cell — verified against the
     * Phase 6 goldens (see wip/mfcc_c_port/numpy_mirror_test.py).         */
    const int WIN_PAD = (MFCC_N_FFT - MFCC_FRAME_LEN) / 2;   /* = 56 */

    for (int f = 0; f < MFCC_N_FRAMES; f++) {
        const int offset = f * MFCC_HOP_LEN;

        /* Steps 1+2: zero-init the FFT input, then fill the centred
         * windowed region with pre-emphasised audio. Pre-emphasis is
         * computed per-sample so we never need a 64 KB intermediate
         * buffer for the whole emphasised signal.                          */
        memset(frame_buf, 0, sizeof frame_buf);
        for (int k = 0; k < MFCC_FRAME_LEN; k++) {
            const int audio_idx = offset + WIN_PAD + k;
            float x;
            if (audio_idx == 0) {
                /* Pre-emphasis boundary: y[0] = x[0] (no x[-1] to read).
                 * With WIN_PAD = 56 this branch is currently dead — the
                 * smallest audio_idx ever computed is 56. Kept anyway so
                 * the function stays correct if anyone changes WIN_PAD
                 * (e.g. by setting FRAME_LEN == N_FFT, eliminating the
                 * centre pad).                                            */
                x = audio_in[0];
            } else if (audio_idx < (int)MFCC_N_SAMPLES) {
                x = audio_in[audio_idx]
                    - MFCC_PRE_EMPHASIS * audio_in[audio_idx - 1];
            } else {
                /* audio_in is exactly N_SAMPLES long; the last few frames
                 * may reach past the end — librosa zero-fills there.
                 * For our config, the highest audio_idx used is
                 * 48*320 + 56 + 399 = 15815 < 16000, so this branch is
                 * also currently dead. Safety net only.                    */
                x = 0.0f;
            }
            frame_buf[WIN_PAD + k] = x * s_hamming[k];
        }

        /* Step 3a: real FFT. arm_rfft_fast_f32 is destructive on its
         * input buffer, hence two separate scratch arrays.                  */
        arm_rfft_fast_f32(&s_rfft, frame_buf, fft_buf, /* ifftFlag */ 0);

        /* Step 3b: power spectrum from CMSIS-DSP packed real-FFT output.
         *
         * Layout (CMSIS-DSP convention):
         *   fft_buf[0]      = Re(X[0])      (DC,      always real)
         *   fft_buf[1]      = Re(X[N/2])    (Nyquist, always real, packed)
         *   fft_buf[2k]     = Re(X[k])      for 1 <= k <= N/2 - 1
         *   fft_buf[2k+1]   = Im(X[k])      for 1 <= k <= N/2 - 1
         */
        power[0]                = fft_buf[0] * fft_buf[0];
        power[MFCC_N_BINS - 1]  = fft_buf[1] * fft_buf[1];
        for (int k = 1; k < MFCC_N_BINS - 1; k++) {
            const float re = fft_buf[2 * k];
            const float im = fft_buf[2 * k + 1];
            power[k] = re * re + im * im;
        }

        /* Step 4: mel filterbank (sparse multiply-accumulate).              */
        for (int m = 0; m < MFCC_N_MELS; m++) {
            const int   bin_start = s_mel_bin_start[m];
            const int   count     = s_mel_bin_count[m];
            const float *w        = &s_mel_weights[s_mel_offset[m]];
            float sum = 0.0f;
            for (int j = 0; j < count; j++) {
                sum += w[j] * power[bin_start + j];
            }
            /* Step 5: natural log with floor.                               */
            log_mel[m] = logf(sum > MFCC_LOG_FLOOR ? sum : MFCC_LOG_FLOOR);
        }

        /* Step 6: DCT-II — output one column of the MFCC matrix.            */
        for (int k = 0; k < MFCC_N_MFCC; k++) {
            float acc = 0.0f;
            for (int m = 0; m < MFCC_N_MELS; m++) {
                acc += s_dct_table[k][m] * log_mel[m];
            }
            mfcc_out[k][f] = acc;
        }
    }

    /* Step 7: per-utterance CMVN (Cepstral Mean & Variance Normalisation).
     *
     * For each of the 40 coefficient rows independently, subtract the
     * temporal mean and divide by std + 1e-8. Output is approximately
     * zero-mean, unit-variance per row, values usually in [-4, +4].        */
    const float n_inv = 1.0f / (float)MFCC_N_FRAMES;
    for (int k = 0; k < MFCC_N_MFCC; k++) {
        float sum = 0.0f;
        for (int f = 0; f < MFCC_N_FRAMES; f++) sum += mfcc_out[k][f];
        const float mean = sum * n_inv;

        float var_sum = 0.0f;
        for (int f = 0; f < MFCC_N_FRAMES; f++) {
            const float d = mfcc_out[k][f] - mean;
            var_sum += d * d;
        }
        const float std = sqrtf(var_sum * n_inv) + 1e-8f;
        const float inv_std = 1.0f / std;

        for (int f = 0; f < MFCC_N_FRAMES; f++) {
            mfcc_out[k][f] = (mfcc_out[k][f] - mean) * inv_std;
        }
    }
}


/* ----------------------------------------------------------------------
 * mfcc_compute_i16 — int16-PCM convenience wrapper.
 *
 * Numerically identical to:
 *     for (i ...) tmp[i] = (float)pcm_in[i] / 32768.0f;
 *     mfcc_compute(tmp, mfcc_out);
 * but folds the int16 -> float conversion into the per-sample read so
 * we don't need a 64 KB intermediate float buffer in SRAM. The audio
 * path produces int16 (audio_capture's ring + last-second snapshot)
 * and the KWS engine just wants the MFCC, so this avoids two reflows
 * of the same data.
 *
 * The 1/32768 scale is exact in float32 (it's a power of two), so the
 * output of this function on a buffer-converted int16 should match
 * mfcc_compute() on the equivalent float buffer to within rounding.
 *
 * **KEEP IN SYNC WITH mfcc_compute() ABOVE.** The framing loop, FFT
 * pack-unpack, mel filterbank, log, DCT, and CMVN are intentionally
 * duplicated rather than factored out: function-pointer indirection
 * would land in the inner loop on every frame (49×) and cost several
 * percent throughput on Cortex-M4F. A divergence here vs the float
 * version is a numerical bug — the only legitimate delta is the
 * `(float)pcm_in[i] * scale` substitution at the audio-fetch line.
 */
void mfcc_compute_i16(const int16_t *pcm_in, mfcc_features_t mfcc_out) {
    float frame_buf[MFCC_N_FFT];
    float fft_buf  [MFCC_N_FFT];
    float power    [MFCC_N_BINS];
    float log_mel  [MFCC_N_MELS];

    const int   WIN_PAD = (MFCC_N_FFT - MFCC_FRAME_LEN) / 2;
    const float SCALE   = 1.0f / 32768.0f;     /* exact in float32 */

    for (int f = 0; f < MFCC_N_FRAMES; f++) {
        const int offset = f * MFCC_HOP_LEN;

        memset(frame_buf, 0, sizeof frame_buf);
        for (int k = 0; k < MFCC_FRAME_LEN; k++) {
            const int audio_idx = offset + WIN_PAD + k;
            float x;
            if (audio_idx == 0) {
                x = (float)pcm_in[0] * SCALE;
            } else if (audio_idx < (int)MFCC_N_SAMPLES) {
                /* Compute pre-emphasis on the int16 inputs first, then
                 * scale once — avoids two multiplies per sample. The
                 * intermediate is exact: |pcm_in[i]| <= 32767, so the
                 * subtraction stays well within int32 range; the result
                 * cast to float is ≤ ±64K, which fits in float32 with
                 * room to spare for the * SCALE. */
                const float a = (float)pcm_in[audio_idx];
                const float b = (float)pcm_in[audio_idx - 1];
                x = (a - MFCC_PRE_EMPHASIS * b) * SCALE;
            } else {
                x = 0.0f;
            }
            frame_buf[WIN_PAD + k] = x * s_hamming[k];
        }

        arm_rfft_fast_f32(&s_rfft, frame_buf, fft_buf, /* ifftFlag */ 0);

        power[0]               = fft_buf[0] * fft_buf[0];
        power[MFCC_N_BINS - 1] = fft_buf[1] * fft_buf[1];
        for (int k = 1; k < MFCC_N_BINS - 1; k++) {
            const float re = fft_buf[2 * k];
            const float im = fft_buf[2 * k + 1];
            power[k] = re * re + im * im;
        }

        for (int m = 0; m < MFCC_N_MELS; m++) {
            const int    bin_start = s_mel_bin_start[m];
            const int    count     = s_mel_bin_count[m];
            const float *w         = &s_mel_weights[s_mel_offset[m]];
            float sum = 0.0f;
            for (int j = 0; j < count; j++) {
                sum += w[j] * power[bin_start + j];
            }
            log_mel[m] = logf(sum > MFCC_LOG_FLOOR ? sum : MFCC_LOG_FLOOR);
        }

        for (int k = 0; k < MFCC_N_MFCC; k++) {
            float acc = 0.0f;
            for (int m = 0; m < MFCC_N_MELS; m++) {
                acc += s_dct_table[k][m] * log_mel[m];
            }
            mfcc_out[k][f] = acc;
        }
    }

    /* CMVN (same as mfcc_compute). */
    const float n_inv = 1.0f / (float)MFCC_N_FRAMES;
    for (int k = 0; k < MFCC_N_MFCC; k++) {
        float sum = 0.0f;
        for (int f = 0; f < MFCC_N_FRAMES; f++) sum += mfcc_out[k][f];
        const float mean = sum * n_inv;

        float var_sum = 0.0f;
        for (int f = 0; f < MFCC_N_FRAMES; f++) {
            const float d = mfcc_out[k][f] - mean;
            var_sum += d * d;
        }
        const float std = sqrtf(var_sum * n_inv) + 1e-8f;
        const float inv_std = 1.0f / std;

        for (int f = 0; f < MFCC_N_FRAMES; f++) {
            mfcc_out[k][f] = (mfcc_out[k][f] - mean) * inv_std;
        }
    }
}
