/*
 * pm32f4xx_conf.h — vendor pack requires this header unconditionally
 * from pm32f4xx.h. For the M0e hello firmware we use NO StdPeriph
 * modules (direct register access only), so this conf is intentionally
 * minimal. M1+ milestones that bring in vendor drivers (RCC_driver,
 * GPIO_driver, I2S_driver, etc.) should add `#include "pm32f4xx_xxx.h"`
 * lines here — see vendor examples under
 * vendor/PM32F407_pack/Projects/.../inc/pm32f4xx_conf.h for the full
 * list.
 */

#ifndef PM32F4XX_CONF_H_HELLO
#define PM32F4XX_CONF_H_HELLO

/* Needed for the uint8_t / uint32_t in the assert_failed prototype —
 * keep this header self-contained so include order doesn't matter. */
#include <stdint.h>

#ifdef USE_FULL_ASSERT
#define assert_param(expr) \
    ((expr) ? (void)0 : assert_failed((uint8_t *)__FILE__, __LINE__))
void assert_failed(uint8_t *file, uint32_t line);
#else
#define assert_param(expr) ((void)0)
#endif

#endif /* PM32F4XX_CONF_H_HELLO */
