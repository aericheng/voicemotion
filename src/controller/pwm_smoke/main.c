/*
 * main.c — pwm_smoke firmware: standalone bring-up for the 5-channel
 * Master PWM driver in src/controller/bsp/pwm_motor.{c,h}.
 *
 * What it proves:
 *   1. Vendor SystemInit landed SYSCLK at 168 MHz (so APB1 timer clock
 *      = 84 MHz, so pwm_motor's PSC=0/ARR=4199 yields exactly 20 kHz).
 *   2. pwm_motor_init() configures PA0/PA6/PA7/PB0/PB1 to AF mode
 *      without disturbing PC3 LED / PA9 USART pins.
 *   3. pwm_motor_set_duty(N, X) drives the right pin at the right duty,
 *      verified on a scope.
 *   4. pwm_motor_stop_all() snaps every output back to 0 V.
 *
 * Round-robin pattern (each loop iteration takes ~7 s):
 *
 *      ┌─ motor 0 (PA6) ─┐  ┌─ motor 1 (PA7) ─┐  …  ┌─ motor 4 (PA0) ─┐
 *      │  duty 50 %, 1 s │  │  duty 50 %, 1 s │     │  duty 50 %, 1 s │
 *      └─────────────────┘  └─────────────────┘     └─────────────────┘
 *      0.4 s all-off ─►  ◄──── 0.4 s all-off ─►   …   ◄──── 0.4 s all-off
 *
 * Put a scope on the channel that's "on" — should see 20 kHz square at
 * 50 % duty for 1 s, then 0 V for 0.4 s, then the next channel lights up.
 *
 * USART1 (PA9, 115200 8N1) prints which motor is active each step so a
 * USB-UART bridge can confirm the firmware is alive even without a scope.
 *
 * LED PC3 toggles at 5 Hz throughout — heartbeat that's independent of
 * the PWM state, so a frozen LED means SysTick / the main loop wedged.
 */

#include <stdint.h>

#include "pm32f4xx.h"
#include "bsp_clock.h"
#include "pwm_motor.h"

/* ---- LED helpers --------------------------------------------------- */

static void led_init(void)
{
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOCEN;
    GPIOC->MODER   &= ~(3U << (3U * 2U));
    GPIOC->MODER   |=  (1U << (3U * 2U));
    GPIOC->OTYPER  &= ~(1U << 3U);
    GPIOC->OSPEEDR &= ~(3U << (3U * 2U));
    GPIOC->PUPDR   &= ~(3U << (3U * 2U));
}

static inline void led_toggle(void) { GPIOC->ODR ^= (1U << 3U); }

/* ---- USART1 helpers ------------------------------------------------ */

static void usart1_init(void)
{
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN;
    RCC->APB2ENR |= RCC_APB2ENR_USART1EN;

    GPIOA->MODER   &= ~(3U << (9U * 2U));
    GPIOA->MODER   |=  (2U << (9U * 2U));
    GPIOA->AFRH    &= ~(0xFU << ((9U - 8U) * 4U));
    GPIOA->AFRH    |=  (7U   << ((9U - 8U) * 4U));
    GPIOA->OSPEEDR |= (3U << (9U * 2U));

    /* APB2 = SystemCoreClock / 2 in our 168 MHz config. */
    const uint32_t pclk2 = SystemCoreClock / 2U;
    USART1->BRR = (pclk2 + (115200U / 2U)) / 115200U;
    USART1->CR1 = USART_CR1_TE | USART_CR1_UE;
}

static void usart1_putc(char c)
{
    while (!(USART1->SR & USART_SR_TXE)) { }
    USART1->DR = (uint8_t)c;
}

static void usart1_puts(const char *s)
{
    while (*s) { usart1_putc(*s++); }
}

static void usart1_print_u32(uint32_t v)
{
    char buf[11];
    int n = 0;
    if (v == 0U) { usart1_putc('0'); return; }
    while (v > 0U) { buf[n++] = (char)('0' + (v % 10U)); v /= 10U; }
    while (n--) { usart1_putc(buf[n]); }
}

/* ---- Heartbeat-while-delaying -------------------------------------- */

/* Sleeps `ms` total but toggles the LED every 100 ms so we get a
 * visible 5 Hz heartbeat throughout. Compare bare bsp_clock_delay_ms()
 * which would freeze the LED for a full second in the duty=50 % step. */
static void delay_with_heartbeat(uint32_t ms)
{
    while (ms >= 100U) {
        bsp_clock_delay_ms(100U);
        led_toggle();
        ms -= 100U;
    }
    if (ms > 0U) {
        bsp_clock_delay_ms(ms);
    }
}

/* ---- Main ---------------------------------------------------------- */

int main(void)
{
    /* Defensive NVIC sweep — same pattern as kws_demo's main.c. Cheap
     * insurance against the BootROM-leftover-IRQ failure mode the team
     * hit on Phase 8 H1. */
    for (int i = 0; i < 8; ++i) {
        NVIC->ICER[i] = 0xFFFFFFFFU;
        NVIC->ICPR[i] = 0xFFFFFFFFU;
    }

    bsp_clock_init();
    led_init();
    usart1_init();
    pwm_motor_init();

    usart1_puts("\r\npwm_smoke: 5-channel Master PWM driver bring-up\r\n");
    usart1_puts("SystemCoreClock = ");
    usart1_print_u32(SystemCoreClock);
    usart1_puts("\r\nexpected: 168000000 (HSE 25 MHz × PLL → 168 MHz)\r\n");
    usart1_puts("\r\npins: m0=PA6  m1=PA7  m2=PB0  m3=PB1  m4=PA0  (carrier 20 kHz)\r\n");
    usart1_puts("\r\n---- round-robin sweep ----\r\n");

    uint32_t cycle = 0U;
    for (;;) {
        ++cycle;
        usart1_puts("cycle #");
        usart1_print_u32(cycle);
        usart1_puts("\r\n");

        for (uint8_t m = 0U; m < PWM_MOTOR_COUNT; ++m) {
            usart1_puts("  m=");
            usart1_print_u32((uint32_t)m);
            usart1_puts(" duty=50%\r\n");

            pwm_motor_set_duty(m, 50U);
            delay_with_heartbeat(1000U);

            pwm_motor_stop_all();
            delay_with_heartbeat(400U);
        }
    }
}
