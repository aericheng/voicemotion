/*
 * main.c — PM32F407 hello blink + USART1 "hello panjit"
 *
 * Minimal bare-metal smoke test for the M0e milestone. Register-level
 * code (no StdPeriph, no HK_EVAL BSP) so this file carries no ARMCC
 * pragma dependencies and compiles cleanly under GCC 15.2.Rel1.
 *
 * Clock model (intentionally lazy):
 *   - No SystemInit / PLL config. After reset we're on HSI @ 16 MHz
 *     driving SYSCLK directly, HCLK = APB1 = APB2 = 16 MHz.
 *   - When M1 brings up WM8978 we'll add a proper 168 MHz clock_init.
 *     For a hello-world that just blinks an LED and talks UART, 16 MHz
 *     is fine.
 *
 * Pinout (verified against docs/03_pm32f407/m4_evb_sheet10_hmi.md):
 *   PC3 — blue LED D48, direct drive through R18=1 kΩ, GPIO output
 *   PA9 — USART1 TX, AF7, 115200 8N1
 *
 * Build: `make compile-check`  (main.c alone, no link)
 *        `make`                (full link; startup.S + .ld landed via PR #44)
 * Flash: `make flash`          (pyOCD via J-Link)
 */

#include "pm32f4xx.h"
#include <stdint.h>

#define HSI_CLOCK_HZ   16000000U
#define UART_BAUD      115200U

/* Crude blocking delay: ~1 ms per (HSI/3000) iterations at -O0. With
 * -O2 the loop body is ~3 instructions, so 1 ms ≈ HSI/3000 iterations.
 * Good enough for a visible LED blink; not a reference clock. */
static void delay_ms(uint32_t ms) {
    for (volatile uint32_t i = 0; i < ms * (HSI_CLOCK_HZ / 3000U); ++i) {
        __asm__ volatile("nop");
    }
}

static void led_init(void) {
    /* Enable GPIOC clock */
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOCEN;

    /* PC3 → general-purpose output, push-pull, no pull */
    GPIOC->MODER   &= ~(3U << (3U * 2U));
    GPIOC->MODER   |=  (1U << (3U * 2U));
    GPIOC->OTYPER  &= ~(1U << 3U);
    GPIOC->OSPEEDR &= ~(3U << (3U * 2U));
    GPIOC->PUPDR   &= ~(3U << (3U * 2U));
}

static inline void led_toggle(void) {
    GPIOC->ODR ^= (1U << 3U);
}

static void usart1_init(uint32_t baud) {
    /* GPIOA + USART1 clocks */
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN;
    RCC->APB2ENR |= RCC_APB2ENR_USART1EN;

    /* PA9 → alternate function, AF7 (USART1_TX) */
    GPIOA->MODER  &= ~(3U << (9U * 2U));
    GPIOA->MODER  |=  (2U << (9U * 2U));    /* AF mode */
    GPIOA->AFRH &= ~(0xFU << ((9U - 8U) * 4U));
    GPIOA->AFRH |=  (7U   << ((9U - 8U) * 4U));
    GPIOA->OSPEEDR |= (3U << (9U * 2U));    /* high speed */

    /* BRR = PCLK / baud (12.4 fixed-point; hardware handles encoding). */
    USART1->BRR = (HSI_CLOCK_HZ + (baud / 2U)) / baud;

    /* Transmit enable + UART enable */
    USART1->CR1 = USART_CR1_TE | USART_CR1_UE;
}

static void usart1_puts(const char *s) {
    while (*s) {
        while (!(USART1->SR & USART_SR_TXE)) { /* wait */ }
        USART1->DR = (uint8_t)*s++;
    }
    while (!(USART1->SR & USART_SR_TC)) { /* final flush */ }
}

int main(void) {
    led_init();
    usart1_init(UART_BAUD);

    usart1_puts("\r\nhello panjit\r\n");

    for (;;) {
        led_toggle();
        usart1_puts(".");
        delay_ms(500U);
    }
}
