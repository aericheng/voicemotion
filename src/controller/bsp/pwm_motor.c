/*
 * pwm_motor.c — TIM2/TIM3 PWM driver. See pwm_motor.h for design intent.
 */

#include "pwm_motor.h"
#include "pm32f4xx.h"

/* 84 MHz APB1 timer clock / (4199 + 1) = 20 kHz. */
#define PWM_ARR  4199U

/* Per-percent CCR step. ARR + 1 = 4200 ticks per period; 4200 / 100 = 42. */
#define PWM_CCR_PER_PCT  42U

void pwm_motor_init(void)
{
    /* --- Peripheral clocks ----------------------------------------------*/
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN | RCC_AHB1ENR_GPIOBEN;
    RCC->APB1ENR |= RCC_APB1ENR_TIM2EN  | RCC_APB1ENR_TIM3EN;

    /* --- GPIOA: PA0 (TIM2_CH1, AF1) + PA6/PA7 (TIM3_CH1/2, AF2) --------*/
    /* MODER: alternate function (10b) on bits [2n+1:2n] */
    GPIOA->MODER &= ~((3U << (0U * 2U)) | (3U << (6U * 2U)) | (3U << (7U * 2U)));
    GPIOA->MODER |=  ((2U << (0U * 2U)) | (2U << (6U * 2U)) | (2U << (7U * 2U)));
    /* OTYPER: push-pull = 0 (default after reset, but be explicit) */
    GPIOA->OTYPER &= ~((1U << 0U) | (1U << 6U) | (1U << 7U));
    /* OSPEEDR: high speed (10b) — 20 kHz is slow but the AF block will
     * slew the pad at full edge rate; explicit setting documents intent. */
    GPIOA->OSPEEDR &= ~((3U << (0U * 2U)) | (3U << (6U * 2U)) | (3U << (7U * 2U)));
    GPIOA->OSPEEDR |=  ((2U << (0U * 2U)) | (2U << (6U * 2U)) | (2U << (7U * 2U)));
    /* PUPDR: no pull (00b, default) */
    GPIOA->PUPDR &= ~((3U << (0U * 2U)) | (3U << (6U * 2U)) | (3U << (7U * 2U)));
    /* AFRL[3:0] = AFSEL0, AFRL[27:24] = AFSEL6, AFRL[31:28] = AFSEL7 */
    GPIOA->AFRL &= ~((0xFU << (0U * 4U)) | (0xFU << (6U * 4U)) | (0xFU << (7U * 4U)));
    GPIOA->AFRL |=  ((1U   << (0U * 4U)) | (2U   << (6U * 4U)) | (2U   << (7U * 4U)));

    /* --- GPIOB: PB0/PB1 (TIM3_CH3/4, AF2) ------------------------------*/
    GPIOB->MODER &= ~((3U << (0U * 2U)) | (3U << (1U * 2U)));
    GPIOB->MODER |=  ((2U << (0U * 2U)) | (2U << (1U * 2U)));
    GPIOB->OTYPER &= ~((1U << 0U) | (1U << 1U));
    GPIOB->OSPEEDR &= ~((3U << (0U * 2U)) | (3U << (1U * 2U)));
    GPIOB->OSPEEDR |=  ((2U << (0U * 2U)) | (2U << (1U * 2U)));
    GPIOB->PUPDR &= ~((3U << (0U * 2U)) | (3U << (1U * 2U)));
    GPIOB->AFRL &= ~((0xFU << (0U * 4U)) | (0xFU << (1U * 4U)));
    GPIOB->AFRL |=  ((2U   << (0U * 4U)) | (2U   << (1U * 4U)));

    /* --- TIM3: 4 channels at 20 kHz, all duties 0 ---------------------*/
    TIM3->CR1   = 0U;
    TIM3->PSC   = 0U;
    TIM3->ARR   = PWM_ARR;
    TIM3->CCR1  = 0U;
    TIM3->CCR2  = 0U;
    TIM3->CCR3  = 0U;
    TIM3->CCR4  = 0U;
    /* CCMR1: CH1 OC1M = 110 (PWM mode 1, bits 6:4) + OC1PE = 1 (preload, bit 3)
     *        CH2 OC2M = 110 (bits 14:12)           + OC2PE = 1 (bit 11) */
    TIM3->CCMR1_Output =(6U << 4U) | (1U << 3U) | (6U << 12U) | (1U << 11U);
    /* CCMR2: CH3 + CH4 same encoding */
    TIM3->CCMR2_Output = (6U << 4U) | (1U << 3U) | (6U << 12U) | (1U << 11U);
    /* CCER: CC1E (bit 0), CC2E (bit 4), CC3E (bit 8), CC4E (bit 12) */
    TIM3->CCER  = (1U << 0U) | (1U << 4U) | (1U << 8U) | (1U << 12U);
    /* ARPE = auto-reload preload on, then enable counter */
    TIM3->CR1   = TIM_CR1_ARPE | TIM_CR1_CEN;
    /* UG: force update event so PSC/ARR/CCR preloads transfer to active */
    TIM3->EGR   = TIM_EGR_UG;

    /* --- TIM2: 1 channel (CH1) at 20 kHz, duty 0 -----------------------*/
    TIM2->CR1   = 0U;
    TIM2->PSC   = 0U;
    TIM2->ARR   = PWM_ARR;
    TIM2->CCR1  = 0U;
    TIM2->CCMR1_Output =(6U << 4U) | (1U << 3U);
    TIM2->CCER  = (1U << 0U);
    TIM2->CR1   = TIM_CR1_ARPE | TIM_CR1_CEN;
    TIM2->EGR   = TIM_EGR_UG;
}

void pwm_motor_set_duty(uint8_t motor_id, uint8_t duty_pct)
{
    if (motor_id >= PWM_MOTOR_COUNT) {
        return;
    }
    /* Slave-protective clamp — see PWM_MOTOR_SLAVE_MAX_PCT in pwm_motor.h.
     * Anything above 95 is silently capped; canonical paths (finger_motion
     * → set_duty) never hit this branch because to_pwm_duty already caps
     * at 95, but an ad-hoc debug call would. The duty=0 path is preserved
     * exactly so SOFTSTOP / "release PID" still works. */
    if (duty_pct > PWM_MOTOR_SLAVE_MAX_PCT) {
        duty_pct = PWM_MOTOR_SLAVE_MAX_PCT;
    }

    const uint32_t ccr = (uint32_t)duty_pct * PWM_CCR_PER_PCT;

    switch (motor_id) {
    case 0U: TIM3->CCR1 = ccr; break;
    case 1U: TIM3->CCR2 = ccr; break;
    case 2U: TIM3->CCR3 = ccr; break;
    case 3U: TIM3->CCR4 = ccr; break;
    case 4U: TIM2->CCR1 = ccr; break;
    default: break;
    }
}

void pwm_motor_stop_all(void)
{
    TIM3->CCR1 = 0U;
    TIM3->CCR2 = 0U;
    TIM3->CCR3 = 0U;
    TIM3->CCR4 = 0U;
    TIM2->CCR1 = 0U;
}
