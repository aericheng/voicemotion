/*
 * pm32f4xx_eval.h — minimal shim for audio_demo build.
 *
 * Vendor `bsp_wm8978.c` does `#include "pm32f4xx_eval.h"` to pull in
 * the EVAL board's BSP (LEDs, push-buttons, COM ports). For the M2
 * audio firmware we only need the codec + I²S code, NOT the EVAL
 * board LEDs or buttons (we drive PC3 / PA9 ourselves in main.c).
 *
 * Importing the full vendor `Boards/Board_PM32F407ZGT6_EVAL/pm32f4xx_eval.{c,h}`
 * pair would compile fine but pull in a few KB of unused LED/COM helpers
 * and force us to track another vendor TU. Cheaper to ship this shim
 * that satisfies bsp_wm8978.c's include without adding code.
 *
 * If a future port of the bsp_wm8978 codebase ever starts calling an
 * EVAL helper directly (e.g. `STM_EVAL_LEDOn`), the link will fail
 * with an unresolved symbol — at that point switch this shim to
 * include the full vendor header from `Boards/.../pm32f4xx_eval.h`.
 */
#ifndef __PM32F4XX_EVAL_H_SHIM
#define __PM32F4XX_EVAL_H_SHIM

#include "pm32f4xx.h"

#endif
