/*
 * pm32f4xx_conf.h — StdPeriph + clock-tree configuration for the M2
 * audio demo.
 *
 * Mirrored from vendor's
 *   vendor/PM32F407_pack/Projects/.../I2S/I2S_Audio/inc/pm32f4xx_conf.h
 * but with the 168 MHz HSE-PLL line uncommented and the StdPeriph
 * driver headers we actually need pulled in here so any TU that
 * includes pm32f4xx.h gets the function declarations transitively
 * (pm32f4xx.h ends with `#include "pm32f4xx_conf.h"`).
 */
#ifndef __PM32F4XX_CONF_H
#define __PM32F4XX_CONF_H

#ifdef __cplusplus
extern "C" {
#endif

/* --- SYSCLK source / target frequency --------------------------------
 *
 * SDD §3.1 + ADR-005: 25 MHz HSE crystal -> main PLL -> 168 MHz SYSCLK.
 * Vendor system_pm32f4xx.c picks SetSysClockTo168_HSE_PLL when both
 * macros below are visible at compile time. Don't switch to HSI-PLL
 * unless the EVB crystal fails — the WM8978 clock tree assumes HSE.   */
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

/* --- Clock-source absolute values -----------------------------------
 *
 * Vendor `system_pm32f4xx.c` expects these as freestanding macros — they
 * appear in identifier position (`SystemCoreClock = HSE_VALUE;`), not
 * inside `#ifdef` guards, so an undefined HSE_VALUE is a hard compile
 * error. Standard STM32-style names; the values match the PM32F407 EVB
 * (per CLAUDE.md §3 + ADR-005).                                        */
#define HSE_VALUE                   ((uint32_t)25000000)   /* 25 MHz crystal */
#define HSI_VALUE                   ((uint32_t)16000000)   /* 16 MHz internal */
#define HSI16M_VALUE                ((uint32_t)16000000)
#define HSI64M_VALUE                ((uint32_t)64000000)
#define LSE_VALUE                   ((uint32_t)32768)
#define LSI_VALUE                   ((uint32_t)32000)
#define EXTCLK_VALUE                ((uint32_t)25000000)
#define HSE_STARTUP_TIMEOUT         ((uint16_t)0x05000)

/* --- Memory map base addresses --------------------------------------
 *
 * Standard ARMv7-M layout (PM32F407 = STM32F407 clone, per CLAUDE.md
 * §3 "PM32F407ZGT7 ARM clone of STM32F407"). Vendor `pm32f4xx.h`
 * defines `RCC_BASE` etc. but NOT the umbrella region origins —
 * `pm32f4xx_rcc.c` and other StdPeriph drivers compute bit-banding
 * aliases from `PERIPH_BASE` / `PERIPH_BB_BASE`, so they must be
 * defined here.
 *
 *   SRAM region                  0x20000000 – 0x2003FFFF (192 KB SRAM1+2)
 *   SRAM bit-banding alias       0x22000000 – ...
 *   Peripheral region            0x40000000 – 0x4FFFFFFF
 *   Peripheral bit-banding alias 0x42000000 – ...
 */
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

/* --- Flash memory base + vector-table offset ------------------------
 *
 * PM32 names the FLASH peripheral *register* base `FLASH_RBASE` (so
 * `FLASH->ACR` resolves), but vendor system_pm32f4xx.c uses `FLASH_BASE`
 * for the Flash *memory* region origin (0x08000000) when relocating the
 * vector table:
 *     SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;
 * Standard ARMv7-M Flash region origin; matches our pm32f407.ld
 * `MEMORY { FLASH (rx) : ORIGIN = 0x08000000, ... }`.                  */
#ifndef FLASH_BASE
#define FLASH_BASE                  ((uint32_t)0x08000000)
#endif
#define VECT_TAB_OFFSET             0x00

/* --- StdPeriph driver headers ---------------------------------------
 *
 * Anything that bsp_wm8978.c / audio_capture.c / main.c actually call.
 * Adding more is harmless (they're #ifndef-guarded) but each adds a
 * bit to the dependency graph; only pull what we use.                  */
#include "pm32f4xx_rcc.h"
#include "pm32f4xx_gpio.h"
#include "pm32f4xx_i2c.h"
#include "pm32f4xx_spi.h"     /* I²S APIs share the SPI peripheral driver */
#include "pm32f4xx_dma.h"
#include "pm32f4xx_misc.h"    /* NVIC_Init / NVIC_PriorityGroupConfig    */

/* --- StdPeriph assert hook ------------------------------------------
 *
 * StdPeriph drivers wrap argument checks in `assert_param()`. Default
 * (no `USE_FULL_ASSERT`) compiles them out for code-size win; flip the
 * define on for bring-up to catch e.g. a wrong I²S audio-freq enum.    */
#ifdef USE_FULL_ASSERT
#define assert_param(expr) \
    ((expr) ? (void)0 : assert_failed((uint8_t *)__FILE__, __LINE__))
void assert_failed(uint8_t *file, uint32_t line);
#else
#define assert_param(expr) ((void)0)
#endif

#ifdef __cplusplus
}
#endif
#endif /* __PM32F4XX_CONF_H */
