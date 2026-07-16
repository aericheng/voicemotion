/*
 * SEGGER_RTT_Conf.h — vanilla SEGGER defaults
 *
 * Stripped from the Zephyr-flavoured upstream copy (which expects Kconfig
 * macros like CONFIG_SEGGER_RTT_MODE that don't exist in our build).
 *
 * Reference: SEGGER J-Link User Guide §8 RTT, default values from
 * SEGGER's standalone Pack.
 */
#ifndef SEGGER_RTT_CONF_H
#define SEGGER_RTT_CONF_H

#define SEGGER_RTT_MAX_NUM_UP_BUFFERS             (2)     /* up-buffers (target -> host) */
#define SEGGER_RTT_MAX_NUM_DOWN_BUFFERS           (2)     /* down-buffers (host -> target) */

#define BUFFER_SIZE_UP                            (1024)  /* terminal channel 0 size */
#define BUFFER_SIZE_DOWN                          (16)    /* terminal channel 0 size */

#define SEGGER_RTT_PRINTF_BUFFER_SIZE             (64)

#define SEGGER_RTT_MODE_DEFAULT                   SEGGER_RTT_MODE_NO_BLOCK_SKIP

/* Cortex-M target — RTT control block is in normal SRAM, no aliasing required. */
#define SEGGER_RTT_ALIGNMENT                      (4)
#define SEGGER_RTT_BUFFER_ALIGNMENT               (4)

/* No need to disable interrupts when accessing the RTT control block on
 * a single-threaded firmware that calls SEGGER_RTT_Write only from
 * thread context (we do, from main()). */
#define SEGGER_RTT__LOCK()
#define SEGGER_RTT__UNLOCK()

#endif /* SEGGER_RTT_CONF_H */
