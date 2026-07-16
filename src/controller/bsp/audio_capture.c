/*
 * audio_capture.c — Mic-capture ring buffer.
 *
 * See audio_capture.h for the SDD §6.1 contract. The vendor I²S/WM8978
 * BSP does the heavy lifting (I²C codec init, I²S2 clocks, DMA double
 * buffer); this file just:
 *
 *   1. Sequences the vendor calls in the right order at init.
 *   2. Hosts a 16 kS ring buffer (32 KB int16) and the head/wrap state.
 *   3. Provides an ISR-safe drain of the DMA chunk into the ring.
 *   4. Atomically snapshots the last second on demand.
 *
 * Ownership of vendor symbols (must match bsp_wm8978.c):
 *
 *   wm8978_Init                              -> codec via I²C1
 *   wm8978_CfgAudioPath(in_path, out_path)   -> route mic to ADC
 *   wm8978_SetMicGain                        -> 0..63 (we use 35 = +24 dB)
 *   I2S_GPIO_Config                          -> AF for PB12/13/14/15 + PC6
 *   I2Sx_Mode_Config(stand, len, freq)       -> SPI2 master clocks
 *   I2Sxext_Mode_Config(stand, len, freq)    -> I2S2_EXT slave RX side
 *   I2Sxext_RX_DMA_Init(buf0, buf1, len)     -> circular DMA, TC IRQ
 *   I2Sxext_Recorde_Start / _Stop            -> DMA gate
 *   I2S_DMA_RX_Callback (extern fn ptr)      -> vendor IRQ hook
 */

#include "audio_capture.h"

#include <string.h>

#include "pm32f4xx.h"
#include "pm32f4xx_spi.h"   /* I²S APIs live here — they share the SPI peripheral */
#include "bsp_wm8978.h"


/* ----- DMA double-buffer + ring ---------------------------------------
 *
 * The vendor RX DMA writes alternately into s_dma_buf[0] and s_dma_buf[1],
 * AUDIO_CAPTURE_DMA_CHUNK halfwords each. On every TC IRQ we copy the
 * just-completed chunk into the ring.
 */

/* DMA buffer stored as uint16_t to match the vendor I2Sxext_RX_DMA_Init
 * signature (`const uint16_t *buffer0/1`). The audio samples are
 * actually signed PCM from the WM8978 ADC; we reinterpret on the way
 * out via int16_t cast in rx_dma_thunk. Storing as uint16_t and
 * casting on read avoids the const-int16_t -> const-uint16_t cast at
 * the DMA-init call site that GCC -O3 -fstrict-aliasing flags.       */
static uint16_t  s_dma_buf[2][AUDIO_CAPTURE_DMA_CHUNK];

/* TX dummy buffer for full-duplex I²S Master Tx clocking — see fix at
 * end of audio_capture_init().  Two halfwords of zero, fed circular by
 * DMA1_Stream4 to SPI2->DR, just to keep BCLK + WS toggling so the
 * Slave Rx (I²S2_ext) side actually sees clocks and produces Rx DMA
 * requests. Buffer content irrelevant — codec OUT_PATH is OFF.         */
static const uint16_t s_tx_zero_buf[2] = { 0, 0 };
static int16_t   s_ring[AUDIO_CAPTURE_RING_SAMPLES];

/* Head index modulo RING_SAMPLES. ISR-only writer, main-thread reader.
 * Declared volatile so the snapshot reader sees the live value.        */
static volatile uint32_t s_ring_head = 0;
static volatile uint32_t s_total_written = 0;

/* Track which DMA buffer the next callback should be servicing.
 * StdPeriph's DMA double-buffer ISR fires once per buffer (TC), and we
 * alternate buf0 / buf1 — track manually since the vendor IRQ hands us
 * a pointer chosen by the callback prototype, not the DMA hardware.   */
static volatile uint8_t s_next_chunk = 0;

/* Last setup error from audio_capture_init(). Polled via
 * audio_capture_get_last_error(). See header for usage pattern.       */
static audio_capture_error_t s_last_error = AUDIO_CAPTURE_OK;

/* Vendor IRQ hook — the vendor handler invokes this on every TC.       */
extern void (*I2S_DMA_RX_Callback)(void);


/* ----- Internal: vendor IRQ -> our callback shim ---------------------- */

static void rx_dma_thunk(void)
{
    /* The vendor handler doesn't pass us the buffer that just finished;
     * we infer it by tracking which one the DMA filled most recently.
     * Initial state s_next_chunk = 0 -> first TC means buf0 is done.
     * Toggle, then dispatch. Reinterpret uint16_t storage as int16_t
     * because the WM8978 ADC produces signed PCM.                       */
    int16_t *done_buf = (int16_t *)s_dma_buf[s_next_chunk];
    s_next_chunk ^= 1;
    audio_capture_dma_callback(done_buf, AUDIO_CAPTURE_DMA_CHUNK);
}


/* ----- Public API ----------------------------------------------------- */

void audio_capture_init(void)
{
    /* Step 1: zero the ring + state. Important if init is called twice. */
    memset(s_ring, 0, sizeof s_ring);
    memset(s_dma_buf, 0, sizeof s_dma_buf);
    s_ring_head     = 0;
    s_total_written = 0;
    s_next_chunk    = 0;
    s_last_error    = AUDIO_CAPTURE_OK;

    /* Step 2: codec power-up + I²C config. wm8978_Init() does:
     *           - I²C1 GPIO + clock config
     *           - chip reset, all-default register state
     *           - PLL not yet running (MCLK comes from SPI2)
     *
     * Vendor return convention is INVERTED vs the usual zero-is-success:
     *   1 = success (codec ACKed I²C address phase),
     *   0 = failure (I²C ACK timeout, codec dead / PB8-9 contended).
     * Confirmed in vendor bsp_wm8978.c:202-203 (header comment) and
     * WM8978_I2C_WriteRegister: line 130/141/152 timeout paths return 0
     * via WM8978_I2C_TIMEOUT_UserCallback, normal path returns 1 at
     * line 170. Bug history: the original `!= 0` check here latched
     * ERR_CODEC on success and silently passed through real failures —
     * Phase 8 RTT diag (2026-05-09) caught it, see
     * docs/06_firmware/phase_8_verification_plan.md H7.
     *
     * We continue with DMA setup either way so the caller gets a
     * deterministic boot path; the failure is latched in s_last_error
     * and surfaced via audio_capture_get_last_error().                  */
    if (wm8978_Init() == 0) {
        s_last_error = AUDIO_CAPTURE_ERR_CODEC;
    }

    /* Step 3: route mic to ADC. The MIC_JACK J19 has Tip -> LIP (left
     * input plus, capacitor-coupled). MIC_LEFT_ON enables that path.
     * ADC_ON powers the on-chip ADC and routes its output to I²S TX.
     * No output path needed for KWS — output stays disabled to save
     * power and avoid unnecessary noise on AVDD.                        */
    wm8978_CfgAudioPath(MIC_LEFT_ON | ADC_ON, OUT_PATH_OFF);

    /* Phase 8 H6 (2026-05-09): MUST configure codec audio interface
     * (R4 + R6) to put it in I²S slave mode. Default R4 after reset
     * has WM8978 in MASTER mode (MS=1) which fights MCU's I²S2 main
     * also-master setup → bus contention → ADC silent.  CfgAudioIF
     * writes R4 = 0x10 (16-bit Phillips, slave) + R6 = 0x000 (codec
     * follows MCU's MCLK). Vendor demo project does this but our
     * audio_capture.c was missing the call — root cause of the
     * "all-zero DMA buffer despite working clocks" symptom. */
    wm8978_CfgAudioIF(I2S_Standard_Phillips, 16U);

    /* +24 dB mic gain (mid-range). Tune empirically once we have EVB
     * audio levels — too low -> low SNR, too high -> clipping at the
     * ADC. Captured audio is int16; aim for typical speech to peak
     * around ±8000 (one fourth of full-scale).                          */
    /* +24 dB mic PGA gain. Phase 8 H6 (2026-05-09): with codec correctly
     * configured as I²S slave (see wm8978_CfgAudioIF below), peak ≈ 1339
     * on normal-volume speech at typical talk distance — well within
     * range, no clipping. Earlier "saturated at 32361" reports were from
     * a transient state before slave-mode fix and shouldn't recur. Tune
     * empirically once H10 keyword recall pass-rate is measured. */
    wm8978_SetMicGain(35);

    /* Step 4: hook our thunk into the vendor IRQ FIRST, before any I²S
     * setup that could enable an interrupt source. The vendor IRQ
     * handler invokes I2S_DMA_RX_Callback() with NO null check, so a
     * spurious or latent TC interrupt firing during DMA-init below
     * with the callback still at its boot-time value (NULL) would
     * branch to address 0 and hard-fault.                               */
    I2S_DMA_RX_Callback = rx_dma_thunk;

    /* Step 5: I²S clocks (master) + RX path (slave) + double-buffer
     * DMA. Phillips 16-bit standard at 16 kHz matches the model input.
     *
     * Important: I2Sx_Mode_Config sets up SPI2 to drive LRC/BCLK/MCLK.
     * Without this the codec receives no clocks and ADC is silent even
     * if the I²C registers say "MIC_LEFT_ON | ADC_ON".                  */
    I2S_GPIO_Config();
    I2Sx_Mode_Config(I2S_Standard_Phillips, I2S_DataFormat_16b,
                     I2S_AudioFreq_16k);
    I2Sxext_Mode_Config(I2S_Standard_Phillips, I2S_DataFormat_16b,
                        I2S_AudioFreq_16k);

    /* DMA arm (double-buffer, circular, halfword, TC IRQ). Buffers are
     * already uint16_t — no cast required. Note: this enables the NVIC
     * interrupt vector but does NOT start the DMA stream — DMA stays
     * gated until I2Sxext_Recorde_Start() in audio_capture_start().     */
    I2Sxext_RX_DMA_Init(s_dma_buf[0], s_dma_buf[1], AUDIO_CAPTURE_DMA_CHUNK);

    /* Phase 8 H6 (2026-05-09 empirical): vendor I2Sxext_RX_DMA_Init's
     * internal NVIC_Init did not stick — chip-side mem32 0xE000E100 read
     * 0x00000000 with bit 14 (DMA1_Stream3_IRQn = 14) clear, so the TC
     * IRQ never fired and the rx_dma_thunk → s_ring chain stayed empty
     * even though s_dma_buf was being filled with real codec samples
     * (peak ≈ ±30000). Belt-and-braces: explicitly enable the IRQ here.
     */
    NVIC_EnableIRQ(DMA1_STREAM3_IRQn);

    /* Phase 8 H6 (2026-05-09): SPI2 main is configured as I²S Master Tx
     * to source BCLK + WS for the codec.  Empirical via JLink: with no
     * data writes to SPI2->DR, BCLK/WS pins stay frozen — the Master Tx
     * state machine on PM32F4 needs continuous DR writes to keep clocks
     * toggling (one DR write = exactly one transfer, observed NDTR
     * decrement).  Without clocks, the Slave Rx side never latches
     * codec ADCDAT and DMA1_Stream3 RX never receives a DMA request.
     * Fix: kick the vendor's I2Sx_TX_DMA_Init using a 2-halfword zero
     * buffer fed circular into SPI2->DR.  Both M0AR and M1AR point at
     * the same const-zero buffer so the bus stays loaded with zeros
     * forever.  Codec output is disabled (OUT_PATH_OFF) so the SD line
     * data is irrelevant — only the clocks matter. */
    I2Sx_TX_DMA_Init(s_tx_zero_buf, s_tx_zero_buf, 2U);
    /* Vendor I2Sx_TX_DMA_Init enables TC IRQ on Stream4 + NVIC for it,
     * but we don't supply an I2S_DMA_TX_Callback (we don't care when TX
     * finishes — the buffer is just zeros recycling forever). The default
     * vendor handler then hits a NULL function pointer → HardFault.
     * Defang both: clear the TC IRQ enable and disable the NVIC vector.
     * The DMA stream itself keeps running circular; we just skip IRQ. */
    DMA_ITConfig(DMA1_Stream4, DMA_IT_TC, DISABLE);
    NVIC_DisableIRQ(DMA1_STREAM4_IRQn);
    DMA_Cmd(DMA1_Stream4, ENABLE);
}


void audio_capture_start(void)
{
    /* Reset the write head — start fresh recordings always begin
     * filling from index 0, so audio_capture_get_last_second() right
     * after a stop produces a deterministic ordering.                   */
    s_ring_head     = 0;
    s_total_written = 0;
    s_next_chunk    = 0;

    I2Sxext_Recorde_Start();

    /* Note: continuous BCLK/WS clocks are sustained by the TX DMA
     * (DMA1_Stream4) circular zero-feed set up in audio_capture_init,
     * NOT by a one-shot SPI2->DR write. We tried that earlier; an
     * empirical NDTR-stuck observation showed PM32F4 I²S Master Tx
     * does NOT self-sustain after one DR write — needs continuous
     * feed. Don't add a SPI2->DR = 0 here unless you also remove the
     * TX DMA, which would be worse (CPU-driven feed instead of DMA). */
}


audio_capture_error_t audio_capture_get_last_error(void)
{
    return s_last_error;
}


uint16_t audio_capture_stop(void)
{
    I2Sxext_Recorde_Stop();

    /* Snapshot the count of samples actually written. uint32_t -> u16
     * clamp because the public API returns 16-bit; values >= 16000
     * report 16000 (= "ring is full").                                  */
    const uint32_t total = s_total_written;
    return (uint16_t)((total > AUDIO_CAPTURE_RING_SAMPLES)
                      ? AUDIO_CAPTURE_RING_SAMPLES
                      : total);
}


/* ISR context. Keep this tight — every cycle here is a cycle the
 * application thread doesn't get to run inference / drive PWM.
 *
 * Phase 8 H10 (2026-05-09): codec is in stereo full-duplex mode by
 * default — DMA delivers L/R interleaved halfwords. The mic is wired
 * only to LIP (J19 Tip), so one channel has real audio (varying
 * samples ~ -1200) while the other is floating ADC bias (constant
 * ~ -168). WHICH channel is L vs R in our DMA stream depends on the
 * WS-phase alignment at I²S enable — empirically observed BOTH
 * orderings on different runs of the same firmware.
 *
 * Pick the channel with the larger absolute value per sample pair —
 * the mic channel always has higher amplitude than the DC bias even
 * during silence, so this auto-selects mic regardless of WS phase.
 * Halves ring fill rate to the expected 16 kHz mono. ~1024 cycles per
 * IRQ at 256 halfwords = ~6 µs per 8 ms = 0.08 % CPU. */
void audio_capture_dma_callback(int16_t *half_buf, uint16_t len)
{
    const uint16_t mono_len = (uint16_t)(len / 2U);
    uint32_t head = s_ring_head;

    for (uint16_t i = 0; i < mono_len; ++i) {
        const int16_t a = half_buf[i * 2U];
        const int16_t b = half_buf[i * 2U + 1U];
        const int32_t aa = (a < 0) ? -a : a;
        const int32_t bb = (b < 0) ? -b : b;
        s_ring[head] = (aa >= bb) ? a : b;
        ++head;
        if (head >= AUDIO_CAPTURE_RING_SAMPLES) head = 0;
    }

    s_ring_head      = head;
    s_total_written += mono_len;
}


void audio_capture_get_last_second(int16_t *out_buf)
{
    /* Atomic snapshot — read both volatile counters ONCE into locals.
     * Reading them twice would let the ISR fire between, producing a
     * mixed (head, total) pair where head reflects post-ISR state but
     * total reflects pre-ISR; the resulting bookkeeping desync would
     * either copy the same chunk twice or skip 256 samples. 32-bit
     * aligned reads are atomic on Cortex-M4, so each individual read
     * is safe; we just need to commit to one consistent value of each.
     *
     * Worst-case race after this latch: the ISR fires DURING the
     * memcpy chain below and writes a fresh chunk over the oldest part
     * of the ring (because we're capturing "head as of T0" but the
     * ring keeps cycling). For KWS the keyword detection window is
     * much wider than the 16 ms ISR period, so a 1-chunk smear at the
     * oldest end of the snapshot is acceptable. If a future use-case
     * needs strict freezing, wrap the call in an IRQ disable around
     * the memcpy.                                                       */
    const uint32_t head  = s_ring_head;
    const uint32_t total = s_total_written;

    if (total < AUDIO_CAPTURE_RING_SAMPLES) {
        /* Less than a full second captured — zero-pad the front.
         * audio_capture_start() resets s_ring_head to 0, so the
         * partial fill is contiguous at s_ring[0..total).                */
        const uint32_t pad = AUDIO_CAPTURE_RING_SAMPLES - total;
        memset(out_buf, 0, pad * sizeof(int16_t));
        memcpy(out_buf + pad, s_ring, total * sizeof(int16_t));
        return;
    }

    /* Full ring. Oldest sample is at `head` (next write position),
     * newest is at `head - 1` (mod ring). Copy oldest -> newest into
     * out_buf in two memcpy()s.                                         */
    const uint32_t tail_count = AUDIO_CAPTURE_RING_SAMPLES - head;
    memcpy(out_buf,                &s_ring[head], tail_count * sizeof(int16_t));
    memcpy(out_buf + tail_count,   &s_ring[0],    head       * sizeof(int16_t));
}
