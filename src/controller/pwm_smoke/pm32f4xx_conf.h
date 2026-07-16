/*
 * pm32f4xx_conf.h — minimal config for the pwm_smoke firmware.
 *
 * pwm_smoke uses pure register-level GPIO + TIM access (see
 * src/controller/bsp/pwm_motor.c), so it does NOT pull in any
 * StdPeriph driver headers. Only the macros vendor's
 * system_pm32f4xx.c reads at compile time are needed:
 *
 *   - SYSCLK_SOURCE / SYSCLK_HSE_PLL_FREQ_168MHz
 *       Pick `SetSysClockTo168_HSE_PLL` so SystemInit lands SYSCLK at
 *       168 MHz. Without these two macros the chip stays on HSI 16 MHz
 *       and the 20 kHz PWM math in pwm_motor.c (which assumes APB1
 *       timer clock = 84 MHz) silently emits ~3.8 kHz instead.
 *
 *   - HSE_VALUE / HSI_VALUE / HSI16M_VALUE / HSI64M_VALUE / LSE_VALUE /
 *     LSI_VALUE / EXTCLK_VALUE / HSE_STARTUP_TIMEOUT
 *       Vendor system file references all of these in identifier
 *       position, undefined → hard compile error.
 *
 *   - SRAM_BASE / PERIPH_BASE / FLASH_BASE / VECT_TAB_OFFSET
 *       SystemInit relocates VTOR to FLASH_BASE | VECT_TAB_OFFSET.
 *
 * NOT included (deliberate): StdPeriph driver headers
 * (pm32f4xx_rcc.h, pm32f4xx_gpio.h, …). The pwm_motor + bsp_clock +
 * main.c chain doesn't call any StdPeriph function — every register
 * is poked directly via CMSIS structs from pm32f4xx.h. This keeps the
 * dependency graph small (no rcc.c / gpio.c link inputs needed).
 */
#ifndef __PM32F4XX_CONF_H
#define __PM32F4XX_CONF_H

#ifdef __cplusplus
extern "C" {
#endif

#define SYSCLK_SRC_PLL              0x1
#define SYSCLK_SRC_HSI16M           0x2
#define SYSCLK_SRC_HSI64M           0x3
#define SYSCLK_SRC_HSE              0x4
#define SYSCLK_SRC_HSE_BYPASS       0x5
#define SYSCLK_SRC_EXTCLK_IO        0x6
#define SYSCLK_SRC_LSI              0x7
#define SYSCLK_SRC_LSE              0x8

#define SYSCLK_SOURCE               SYSCLK_SRC_PLL
#define SYSCLK_HSE_PLL_FREQ_168MHz  168000000

#define HSE_VALUE                   ((uint32_t)25000000)
#define HSI_VALUE                   ((uint32_t)16000000)
#define HSI16M_VALUE                ((uint32_t)16000000)
#define HSI64M_VALUE                ((uint32_t)64000000)
#define LSE_VALUE                   ((uint32_t)32768)
#define LSI_VALUE                   ((uint32_t)32000)
#define EXTCLK_VALUE                ((uint32_t)25000000)
#define HSE_STARTUP_TIMEOUT         ((uint16_t)0x05000)

#ifndef SRAM_BASE
#define SRAM_BASE                   ((uint32_t)0x20000000)
#endif
#ifndef SRAM_BB_BASE
#define SRAM_BB_BASE                ((uint32_t)0x22000000)
#endif
#ifndef PERIPH_BASE
#define PERIPH_BASE                 ((uint32_t)0x40000000)
#endif
#ifndef PERIPH_BB_BASE
#define PERIPH_BB_BASE              ((uint32_t)0x42000000)
#endif

#ifndef FLASH_BASE
#define FLASH_BASE                  ((uint32_t)0x08000000)
#endif
#define VECT_TAB_OFFSET             0x00

/* StdPeriph drivers compiled out. assert_param is a no-op so any vendor
 * code accidentally pulled into the link via headers still parses. */
#define assert_param(expr)          ((void)0)

#ifdef __cplusplus
}
#endif
#endif /* __PM32F4XX_CONF_H */
