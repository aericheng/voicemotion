/*
 * main.c — M2 milestone smoke test (mic capture via WM8978 / I²S2 DMA).
 *
 * What it proves:
 *   1. Vendor SystemInit landed SYSCLK at 168 MHz + PLLI2S correct.
 *   2. WM8978 codec answered I²C and accepted the mic-route config.
 *   3. I²S2 + DMA drained 16 kHz int16 PCM into the ring buffer.
 *   4. The ring buffer's last-second snapshot returned non-silent audio.
 *
 * Pinout (PM32F407 EVB, see SDD §3.1 + audio_demo/README):
 *   PC3       blue LED D48        — heartbeat blink
 *   PA9       USART1 TX, AF7      — log @ 115200 8N1 to USB-UART bridge
 *   PB12/13/15  I²S2 LRCK/CK/SD   — driven by master path
 *   PB14      I²S2_EXT SD (RX)    — codec ADC -> PM32F407
 *   PC6       I²S2 MCK            — master clock to codec (PLLI2S)
 *   PB8/PB9   I²C1 SCL/SDA, AF4   — codec register config
 *
 * Expected serial output, one full pass:
 *
 *   M2 audio capture demo
 *   SystemCoreClock = 168000000
 *   audio_capture_init OK
 *   recording 1.1 s ...
 *   captured N=16000 samples
 *   first 16 samples (signed int16):
 *      <16 hex words>
 *   peak amplitude = <0..32767>
 *   blinking forever, speak now to keep the LED going
 *
 * If `peak amplitude` is < ~50 the codec route or PLLI2S is broken;
 * if it's stuck at 0 the I²C ACK probably timed out (audio_capture_init
 * latches AUDIO_CAPTURE_ERR_CODEC and we fast-blink the LED instead).
 */

#include <stdint.h>

#include "pm32f4xx.h"

#include "audio_capture.h"
#include "bsp_clock.h"


/* ------------------------------------------------------------------ *
 *  Local helpers — minimal LED + USART driver, no StdPeriph required
 *  for these because the M0 hello already runs them at register level
 *  and we want to keep the audio-demo's own surface area tiny.
 * ------------------------------------------------------------------ */

static void led_init(void)
{
    /* PC3 -> general-purpose output, push-pull, no pull. */
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOCEN;

    GPIOC->MODER   &= ~(3U << (3U * 2U));
    GPIOC->MODER   |=  (1U << (3U * 2U));
    GPIOC->OTYPER  &= ~(1U << 3U);
    GPIOC->OSPEEDR &= ~(3U << (3U * 2U));
    GPIOC->PUPDR   &= ~(3U << (3U * 2U));
}

static inline void led_toggle(void)   { GPIOC->ODR ^= (1U << 3U); }
static inline void led_off(void)      { GPIOC->ODR &= ~(1U << 3U); }


/* USART1 @ 115200 8N1 on PA9. APB2 is HCLK / 2 = 84 MHz post-PLL.
 * BRR computation matches the StdPeriph `USART_Init` formula closely
 * enough for 115200 (well within 8N1's ±2 % tolerance). */
static void usart1_init(void)
{
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN;
    RCC->APB2ENR |= RCC_APB2ENR_USART1EN;

    /* PA9 -> AF mode, AF7. */
    GPIOA->MODER  &= ~(3U << (9U * 2U));
    GPIOA->MODER  |=  (2U << (9U * 2U));
    GPIOA->AFRH   &= ~(0xFU << ((9U - 8U) * 4U));
    GPIOA->AFRH   |=  (7U   << ((9U - 8U) * 4U));
    GPIOA->OSPEEDR |= (3U << (9U * 2U));

    /* APB2 = SystemCoreClock / 2 in our 168 MHz config (HPRE=1, PPRE2=2).
     * 115200 baud BRR = APB2 / 115200 ≈ 729 (fractional part rounds OK). */
    const uint32_t pclk2 = SystemCoreClock / 2U;
    USART1->BRR = (pclk2 + (115200U / 2U)) / 115200U;

    USART1->CR1 = USART_CR1_TE | USART_CR1_UE;
}

static void usart1_putc(char c)
{
    while (!(USART1->SR & USART_SR_TXE)) { /* spin */ }
    USART1->DR = (uint8_t)c;
}

static void usart1_puts(const char *s)
{
    while (*s) { usart1_putc(*s++); }
}

/* Print a uint32 in decimal (max 10 digits). Avoids printf to keep
 * the firmware out of newlib's _write/_read syscalls. */
static void usart1_print_u32(uint32_t v)
{
    char  buf[11];
    int   n = 0;
    if (v == 0U) { usart1_putc('0'); return; }
    while (v > 0U) {
        buf[n++] = (char)('0' + (v % 10U));
        v /= 10U;
    }
    while (n--) { usart1_putc(buf[n]); }
}

/* Print a uint8 as two hex digits. */
static void usart1_print_hex8(uint8_t v)
{
    static const char H[] = "0123456789ABCDEF";
    usart1_putc(H[(v >> 4) & 0xFU]);
    usart1_putc(H[ v       & 0xFU]);
}


/* ------------------------------------------------------------------ *
 *  Application
 * ------------------------------------------------------------------ */

/* 1 second of int16 mono PCM. Lives in BSS so we don't blow the stack
 * (32 KB on top of audio_capture's own ring would cost 64 KB stack). */
static int16_t g_capture_snapshot[AUDIO_CAPTURE_RING_SAMPLES];

static uint16_t snapshot_peak_abs(const int16_t *buf, uint32_t n)
{
    int32_t peak = 0;
    for (uint32_t i = 0U; i < n; ++i) {
        int32_t v = buf[i];
        if (v < 0) v = -v;
        if (v > peak) peak = v;
    }
    /* Snapshot is int16 so |v| fits in uint15 — uint16 cast is safe. */
    return (uint16_t)peak;
}

int main(void)
{
    /* SystemInit (vendor) has already run, courtesy of startup_pm32f407.S
     * Reset_Handler. SystemCoreClock is now 168 MHz; PLLI2S is up too.   */
    bsp_clock_init();
    led_init();
    usart1_init();

    usart1_puts("\r\nM2 audio capture demo\r\n");
    usart1_puts("SystemCoreClock = ");
    usart1_print_u32(SystemCoreClock);
    usart1_puts("\r\n");

    audio_capture_init();
    if (audio_capture_get_last_error() != AUDIO_CAPTURE_OK) {
        usart1_puts("ERROR: audio_capture_init failed (codec/I2C)\r\n");
        /* Fast blink as the visible error indicator. Don't return — main
         * returning lands in the safety-net infinite loop in startup.S. */
        for (;;) {
            led_toggle();
            bsp_clock_delay_ms(100U);
        }
    }
    usart1_puts("audio_capture_init OK\r\n");

    audio_capture_start();
    usart1_puts("recording 1.1 s ...\r\n");
    bsp_clock_delay_ms(1100U);

    const uint16_t got = audio_capture_stop();
    usart1_puts("captured N=");
    usart1_print_u32(got);
    usart1_puts(" samples\r\n");

    audio_capture_get_last_second(g_capture_snapshot);

    usart1_puts("first 16 samples (signed int16): ");
    for (uint32_t i = 0U; i < 16U; ++i) {
        const uint16_t u = (uint16_t)g_capture_snapshot[i];
        usart1_print_hex8((uint8_t)(u >> 8));
        usart1_print_hex8((uint8_t)(u & 0xFFU));
        usart1_putc(' ');
    }
    usart1_puts("\r\n");

    const uint16_t peak = snapshot_peak_abs(g_capture_snapshot,
                                            AUDIO_CAPTURE_RING_SAMPLES);
    usart1_puts("peak amplitude = ");
    usart1_print_u32(peak);
    usart1_puts("\r\n");

    usart1_puts("blinking forever, speak now to keep the LED going\r\n");

    /* Idle blink. If we wanted to extend the demo to a continuous-record
     * loopback, this would be the place to start audio_capture_start()
     * again and dump peaks periodically. */
    for (;;) {
        led_toggle();
        bsp_clock_delay_ms(500U);
    }
}
