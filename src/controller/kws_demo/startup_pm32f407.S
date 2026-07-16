/**
 * startup_pm32f407.S — GCC reset handler + interrupt vector table
 * for PM32F407ZGT7 (Cortex-M4F, ARM clone of STM32F407).
 *
 * Ported from vendor/PM32F407_pack/Libraries/CMSIS/PM32F4xx/Source/ARM/
 * startup_pm32f4xx.s (ARMCC) to GCC asm syntax. Only the reset handler
 * actually runs on boot; all IRQ vectors weak-alias to Default_Handler
 * so future firmware can override only the handlers it needs by
 * defining a same-named C function.
 *
 * Reset sequence (per issue #7 spec):
 *   1. Load SP from vector[0] (set by hardware; this module places
 *      _estack there).
 *   2. Copy .data from LMA (Flash) to VMA (SRAM).
 *   3. Zero .bss.
 *   4. Enable FPU (CPACR[23:20] = 0xF) BEFORE any C code runs;
 *      required because CFLAGS uses -mfpu=fpv4-sp-d16 -mfloat-abi=hard.
 *   5. Call SystemInit (vendor system_pm32f4xx.c — configures PLL
 *      to 168 MHz from HSE 25 MHz). Safe even if the hello test uses
 *      HSI; SystemInit handles both.
 *   6. Call __libc_init_array (C++ ctors / early init).
 *   7. Call main.
 *   8. Infinite loop if main returns.
 *
 * Cortex-M4 vector table layout (first 16 entries are the core
 * exceptions mandated by ARM; entries 16+ are device-specific IRQs).
 * Addresses are placed big-endian-by-default via GCC .word.
 *
 * References:
 *   - ARM Cortex-M4 Generic User Guide (DUI0553B)
 *   - PM32F40x_PM32F41x 用户手冊 V2.2 §interrupts
 *   - CMSIS 5 reference startup files
 */

	.syntax	unified
	.cpu	cortex-m4
	.fpu	fpv4-sp-d16
	.thumb

	.global	g_pfnVectors
	.global	Default_Handler
	.global	Reset_Handler

/* ----------------------------------------------------------------
 * Linker-script exported symbols used below — pm32f407.ld provides:
 *   _sidata  — .data LMA (start of initialiser image in Flash)
 *   _sdata   — .data VMA (RAM start)
 *   _edata   — .data VMA (RAM end)
 *   _sbss    — .bss VMA start
 *   _ebss    — .bss VMA end
 *   _estack  — top of SRAM (initial SP)
 *
 * (Earlier revisions of this file had `.word _sidata` etc. as bare
 * directives at this point — those put 5 unused words / 20 bytes into
 * `.text` because they sat outside any `.section`. Linker placed them
 * before .text.Reset_Handler so they were never executed but still
 * consumed Flash. Removed 2026-05-09; documenting symbol contract
 * here as a comment instead.)
 * ---------------------------------------------------------------- */

/* ============================================================== */
/* Reset handler                                                  */
/* ============================================================== */

	.section	.text.Reset_Handler
	.weak	Reset_Handler
	.type	Reset_Handler, %function
Reset_Handler:
	/* At entry: SP already loaded from vector[0] by hardware. */
	ldr	sp, =_estack

	/* -- 1. Enable FPU (CPACR bits [23:20] = full access for CP10/CP11). --
	 * Must happen BEFORE any C function is called, because CFLAGS
	 * enables hard-float and the compiler is free to emit VFP
	 * instructions in ANY function — including SystemInit.
	 * CPACR address: 0xE000ED88.
	 */
	ldr	r0, =0xE000ED88
	ldr	r1, [r0]
	orr	r1, r1, #(0xF << 20)
	str	r1, [r0]
	dsb
	isb

	/* -- 2. Copy .data from Flash (LMA) to SRAM (VMA). -- */
	ldr	r0, =_sdata       /* dst (RAM) */
	ldr	r1, =_edata
	ldr	r2, =_sidata      /* src (Flash) */
	movs	r3, #0
	b	LoopCopyDataInit
CopyDataInit:
	ldr	r4, [r2, r3]
	str	r4, [r0, r3]
	adds	r3, r3, #4
LoopCopyDataInit:
	adds	r4, r0, r3
	cmp	r4, r1
	bcc	CopyDataInit

	/* -- 3. Zero .bss. -- */
	ldr	r2, =_sbss
	ldr	r4, =_ebss
	movs	r3, #0
	b	LoopFillZerobss
FillZerobss:
	str	r3, [r2]
	adds	r2, r2, #4
LoopFillZerobss:
	cmp	r2, r4
	bcc	FillZerobss

	/* -- 4. SystemInit (vendor BSP). Configures PLL → 168 MHz. -- */
	bl	SystemInit

	/* -- 5. C runtime init (static ctors, etc.). Empty under newlib-nano
	 *      unless C++ globals are present — safe to call either way.
	 */
	bl	__libc_init_array

	/* -- 6. main. -- */
	bl	main

	/* -- 7. Safety net: main should not return. If it does, park. -- */
LoopForever:
	b	LoopForever

	.size	Reset_Handler, .-Reset_Handler

/* ============================================================== */
/* Default handler — any unoverridden IRQ lands here and spins.   */
/* ============================================================== */

	.section	.text.Default_Handler,"ax",%progbits
Default_Handler:
InfLoop:
	b	InfLoop
	.size	Default_Handler, .-Default_Handler

/* ============================================================== */
/* Weak SystemInit — empty stub so hello can build without the    */
/* vendor BSP. Real firmware pulls in system_pm32f4xx.c from      */
/* vendor/PM32F407_pack to get the 168 MHz PLL configuration.     */
/* For hello the MCU runs at default HSI (16 MHz), which is fine  */
/* for blinking + 115200 UART. main.c's delay loop assumes HSI.   */
/* ============================================================== */

	.section	.text.SystemInit,"ax",%progbits
	.weak	SystemInit
	.type	SystemInit, %function
	.thumb_func
SystemInit:
	bx	lr
	.size	SystemInit, .-SystemInit

/* ============================================================== */
/* Vector table                                                    */
/* ============================================================== */

	.section	.isr_vector,"a",%progbits
	.type	g_pfnVectors, %object
	.size	g_pfnVectors, .-g_pfnVectors

g_pfnVectors:
	/* -- Core exceptions (16 entries, ARMv7-M mandated). -- */
	.word	_estack                 /*  0: Initial SP */
	.word	Reset_Handler           /*  1: Reset */
	.word	NMI_Handler             /*  2: NMI */
	.word	HardFault_Handler       /*  3: Hard Fault */
	.word	MemManage_Handler       /*  4: MPU Fault */
	.word	BusFault_Handler        /*  5: Bus Fault */
	.word	UsageFault_Handler      /*  6: Usage Fault */
	.word	0                       /*  7: Reserved */
	.word	0                       /*  8: Reserved */
	.word	0                       /*  9: Reserved */
	.word	0                       /* 10: Reserved */
	.word	SVC_Handler             /* 11: SVCall */
	.word	DebugMon_Handler        /* 12: Debug Monitor */
	.word	0                       /* 13: Reserved */
	.word	PendSV_Handler          /* 14: PendSV */
	.word	SysTick_Handler         /* 15: SysTick */

	/* -- Device-specific IRQs (PM32F4xx: 82 entries). -- */
	.word	WWDG_IRQHandler                    /* 16 */
	.word	PVD_IRQHandler
	.word	TAMP_STAMP_IRQHandler
	.word	RTC_WKUP_IRQHandler
	.word	FLASH_IRQHandler                   /* 20 */
	.word	RCC_IRQHandler
	.word	EXTI0_IRQHandler
	.word	EXTI1_IRQHandler
	.word	EXTI2_IRQHandler
	.word	EXTI3_IRQHandler                   /* 25 */
	.word	EXTI4_IRQHandler
	.word	DMA1_Stream0_IRQHandler
	.word	DMA1_Stream1_IRQHandler
	.word	DMA1_Stream2_IRQHandler
	.word	DMA1_Stream3_IRQHandler            /* 30 */
	.word	DMA1_Stream4_IRQHandler
	.word	DMA1_Stream5_IRQHandler
	.word	DMA1_Stream6_IRQHandler
	.word	ADC_IRQHandler
	.word	CAN1_TX_IRQHandler                 /* 35 */
	.word	CAN1_RX0_IRQHandler
	.word	CAN1_RX1_IRQHandler
	.word	CAN1_SCE_IRQHandler
	.word	EXTI9_5_IRQHandler
	.word	TIM1_BRK_TIM9_IRQHandler           /* 40 */
	.word	TIM1_UP_TIM10_IRQHandler
	.word	TIM1_TRG_COM_TIM11_IRQHandler
	.word	TIM1_CC_IRQHandler
	.word	TIM2_IRQHandler
	.word	TIM3_IRQHandler                    /* 45 */
	.word	TIM4_IRQHandler
	.word	I2C1_EV_IRQHandler
	.word	I2C1_ER_IRQHandler
	.word	I2C2_EV_IRQHandler
	.word	I2C2_ER_IRQHandler                 /* 50 */
	.word	SPI1_IRQHandler
	.word	SPI2_IRQHandler
	.word	USART1_IRQHandler
	.word	USART2_IRQHandler
	.word	USART3_IRQHandler                  /* 55 */
	.word	EXTI15_10_IRQHandler
	.word	RTC_Alarm_IRQHandler
	.word	OTG_FS_WKUP_IRQHandler
	.word	TIM8_BRK_TIM12_IRQHandler
	.word	TIM8_UP_TIM13_IRQHandler           /* 60 */
	.word	TIM8_TRG_COM_TIM14_IRQHandler
	.word	TIM8_CC_IRQHandler
	.word	DMA1_Stream7_IRQHandler
	.word	FSMC_IRQHandler
	.word	SDIO_IRQHandler                    /* 65 */
	.word	TIM5_IRQHandler
	.word	SPI3_IRQHandler
	.word	UART4_IRQHandler
	.word	UART5_IRQHandler
	.word	TIM6_DAC_IRQHandler                /* 70 */
	.word	TIM7_IRQHandler
	.word	DMA2_Stream0_IRQHandler
	.word	DMA2_Stream1_IRQHandler
	.word	DMA2_Stream2_IRQHandler
	.word	DMA2_Stream3_IRQHandler            /* 75 */
	.word	DMA2_Stream4_IRQHandler
	.word	ETH_IRQHandler
	.word	ETH_WKUP_IRQHandler
	.word	CAN2_TX_IRQHandler
	.word	CAN2_RX0_IRQHandler                /* 80 */
	.word	CAN2_RX1_IRQHandler
	.word	CAN2_SCE_IRQHandler
	.word	OTG_FS_IRQHandler
	.word	DMA2_Stream5_IRQHandler
	.word	DMA2_Stream6_IRQHandler            /* 85 */
	.word	DMA2_Stream7_IRQHandler
	.word	USART6_IRQHandler
	.word	I2C3_EV_IRQHandler
	.word	I2C3_ER_IRQHandler
	.word	OTG_HS_EP1_OUT_IRQHandler          /* 90 */
	.word	OTG_HS_EP1_IN_IRQHandler
	.word	OTG_HS_WKUP_IRQHandler
	.word	OTG_HS_IRQHandler
	.word	DCMI_IRQHandler
	.word	CRYP_IRQHandler                    /* 95 */
	.word	HASH_RNG_IRQHandler
	.word	FPU_IRQHandler
	.word	UART7_IRQHandler
	.word	UART8_IRQHandler
	.word	SPI4_IRQHandler                    /* 100 */
	.word	SPI5_IRQHandler
	.word	SPI6_IRQHandler
	.word	SAI1_IRQHandler
	.word	LTDC_IRQHandler
	.word	LTDC_ER_IRQHandler                 /* 105 */
	.word	DMA2D_IRQHandler
	.word	QSPI_IRQHandler

/* ============================================================== */
/* Weak aliases — every IRQ defaults to Default_Handler.          */
/* Override in C code via matching symbol name.                   */
/* ============================================================== */

	.weak	NMI_Handler
	.thumb_set NMI_Handler,Default_Handler

	.weak	HardFault_Handler
	.thumb_set HardFault_Handler,Default_Handler

	.weak	MemManage_Handler
	.thumb_set MemManage_Handler,Default_Handler

	.weak	BusFault_Handler
	.thumb_set BusFault_Handler,Default_Handler

	.weak	UsageFault_Handler
	.thumb_set UsageFault_Handler,Default_Handler

	.weak	SVC_Handler
	.thumb_set SVC_Handler,Default_Handler

	.weak	DebugMon_Handler
	.thumb_set DebugMon_Handler,Default_Handler

	.weak	PendSV_Handler
	.thumb_set PendSV_Handler,Default_Handler

	.weak	SysTick_Handler
	.thumb_set SysTick_Handler,Default_Handler

	/* -- Device IRQs -- */
	.weak	WWDG_IRQHandler
	.thumb_set WWDG_IRQHandler,Default_Handler
	.weak	PVD_IRQHandler
	.thumb_set PVD_IRQHandler,Default_Handler
	.weak	TAMP_STAMP_IRQHandler
	.thumb_set TAMP_STAMP_IRQHandler,Default_Handler
	.weak	RTC_WKUP_IRQHandler
	.thumb_set RTC_WKUP_IRQHandler,Default_Handler
	.weak	FLASH_IRQHandler
	.thumb_set FLASH_IRQHandler,Default_Handler
	.weak	RCC_IRQHandler
	.thumb_set RCC_IRQHandler,Default_Handler
	.weak	EXTI0_IRQHandler
	.thumb_set EXTI0_IRQHandler,Default_Handler
	.weak	EXTI1_IRQHandler
	.thumb_set EXTI1_IRQHandler,Default_Handler
	.weak	EXTI2_IRQHandler
	.thumb_set EXTI2_IRQHandler,Default_Handler
	.weak	EXTI3_IRQHandler
	.thumb_set EXTI3_IRQHandler,Default_Handler
	.weak	EXTI4_IRQHandler
	.thumb_set EXTI4_IRQHandler,Default_Handler
	.weak	DMA1_Stream0_IRQHandler
	.thumb_set DMA1_Stream0_IRQHandler,Default_Handler
	.weak	DMA1_Stream1_IRQHandler
	.thumb_set DMA1_Stream1_IRQHandler,Default_Handler
	.weak	DMA1_Stream2_IRQHandler
	.thumb_set DMA1_Stream2_IRQHandler,Default_Handler
	.weak	DMA1_Stream3_IRQHandler
	.thumb_set DMA1_Stream3_IRQHandler,Default_Handler
	.weak	DMA1_Stream4_IRQHandler
	.thumb_set DMA1_Stream4_IRQHandler,Default_Handler
	.weak	DMA1_Stream5_IRQHandler
	.thumb_set DMA1_Stream5_IRQHandler,Default_Handler
	.weak	DMA1_Stream6_IRQHandler
	.thumb_set DMA1_Stream6_IRQHandler,Default_Handler
	.weak	ADC_IRQHandler
	.thumb_set ADC_IRQHandler,Default_Handler
	.weak	CAN1_TX_IRQHandler
	.thumb_set CAN1_TX_IRQHandler,Default_Handler
	.weak	CAN1_RX0_IRQHandler
	.thumb_set CAN1_RX0_IRQHandler,Default_Handler
	.weak	CAN1_RX1_IRQHandler
	.thumb_set CAN1_RX1_IRQHandler,Default_Handler
	.weak	CAN1_SCE_IRQHandler
	.thumb_set CAN1_SCE_IRQHandler,Default_Handler
	.weak	EXTI9_5_IRQHandler
	.thumb_set EXTI9_5_IRQHandler,Default_Handler
	.weak	TIM1_BRK_TIM9_IRQHandler
	.thumb_set TIM1_BRK_TIM9_IRQHandler,Default_Handler
	.weak	TIM1_UP_TIM10_IRQHandler
	.thumb_set TIM1_UP_TIM10_IRQHandler,Default_Handler
	.weak	TIM1_TRG_COM_TIM11_IRQHandler
	.thumb_set TIM1_TRG_COM_TIM11_IRQHandler,Default_Handler
	.weak	TIM1_CC_IRQHandler
	.thumb_set TIM1_CC_IRQHandler,Default_Handler
	.weak	TIM2_IRQHandler
	.thumb_set TIM2_IRQHandler,Default_Handler
	.weak	TIM3_IRQHandler
	.thumb_set TIM3_IRQHandler,Default_Handler
	.weak	TIM4_IRQHandler
	.thumb_set TIM4_IRQHandler,Default_Handler
	.weak	I2C1_EV_IRQHandler
	.thumb_set I2C1_EV_IRQHandler,Default_Handler
	.weak	I2C1_ER_IRQHandler
	.thumb_set I2C1_ER_IRQHandler,Default_Handler
	.weak	I2C2_EV_IRQHandler
	.thumb_set I2C2_EV_IRQHandler,Default_Handler
	.weak	I2C2_ER_IRQHandler
	.thumb_set I2C2_ER_IRQHandler,Default_Handler
	.weak	SPI1_IRQHandler
	.thumb_set SPI1_IRQHandler,Default_Handler
	.weak	SPI2_IRQHandler
	.thumb_set SPI2_IRQHandler,Default_Handler
	.weak	USART1_IRQHandler
	.thumb_set USART1_IRQHandler,Default_Handler
	.weak	USART2_IRQHandler
	.thumb_set USART2_IRQHandler,Default_Handler
	.weak	USART3_IRQHandler
	.thumb_set USART3_IRQHandler,Default_Handler
	.weak	EXTI15_10_IRQHandler
	.thumb_set EXTI15_10_IRQHandler,Default_Handler
	.weak	RTC_Alarm_IRQHandler
	.thumb_set RTC_Alarm_IRQHandler,Default_Handler
	.weak	OTG_FS_WKUP_IRQHandler
	.thumb_set OTG_FS_WKUP_IRQHandler,Default_Handler
	.weak	TIM8_BRK_TIM12_IRQHandler
	.thumb_set TIM8_BRK_TIM12_IRQHandler,Default_Handler
	.weak	TIM8_UP_TIM13_IRQHandler
	.thumb_set TIM8_UP_TIM13_IRQHandler,Default_Handler
	.weak	TIM8_TRG_COM_TIM14_IRQHandler
	.thumb_set TIM8_TRG_COM_TIM14_IRQHandler,Default_Handler
	.weak	TIM8_CC_IRQHandler
	.thumb_set TIM8_CC_IRQHandler,Default_Handler
	.weak	DMA1_Stream7_IRQHandler
	.thumb_set DMA1_Stream7_IRQHandler,Default_Handler
	.weak	FSMC_IRQHandler
	.thumb_set FSMC_IRQHandler,Default_Handler
	.weak	SDIO_IRQHandler
	.thumb_set SDIO_IRQHandler,Default_Handler
	.weak	TIM5_IRQHandler
	.thumb_set TIM5_IRQHandler,Default_Handler
	.weak	SPI3_IRQHandler
	.thumb_set SPI3_IRQHandler,Default_Handler
	.weak	UART4_IRQHandler
	.thumb_set UART4_IRQHandler,Default_Handler
	.weak	UART5_IRQHandler
	.thumb_set UART5_IRQHandler,Default_Handler
	.weak	TIM6_DAC_IRQHandler
	.thumb_set TIM6_DAC_IRQHandler,Default_Handler
	.weak	TIM7_IRQHandler
	.thumb_set TIM7_IRQHandler,Default_Handler
	.weak	DMA2_Stream0_IRQHandler
	.thumb_set DMA2_Stream0_IRQHandler,Default_Handler
	.weak	DMA2_Stream1_IRQHandler
	.thumb_set DMA2_Stream1_IRQHandler,Default_Handler
	.weak	DMA2_Stream2_IRQHandler
	.thumb_set DMA2_Stream2_IRQHandler,Default_Handler
	.weak	DMA2_Stream3_IRQHandler
	.thumb_set DMA2_Stream3_IRQHandler,Default_Handler
	.weak	DMA2_Stream4_IRQHandler
	.thumb_set DMA2_Stream4_IRQHandler,Default_Handler
	.weak	ETH_IRQHandler
	.thumb_set ETH_IRQHandler,Default_Handler
	.weak	ETH_WKUP_IRQHandler
	.thumb_set ETH_WKUP_IRQHandler,Default_Handler
	.weak	CAN2_TX_IRQHandler
	.thumb_set CAN2_TX_IRQHandler,Default_Handler
	.weak	CAN2_RX0_IRQHandler
	.thumb_set CAN2_RX0_IRQHandler,Default_Handler
	.weak	CAN2_RX1_IRQHandler
	.thumb_set CAN2_RX1_IRQHandler,Default_Handler
	.weak	CAN2_SCE_IRQHandler
	.thumb_set CAN2_SCE_IRQHandler,Default_Handler
	.weak	OTG_FS_IRQHandler
	.thumb_set OTG_FS_IRQHandler,Default_Handler
	.weak	DMA2_Stream5_IRQHandler
	.thumb_set DMA2_Stream5_IRQHandler,Default_Handler
	.weak	DMA2_Stream6_IRQHandler
	.thumb_set DMA2_Stream6_IRQHandler,Default_Handler
	.weak	DMA2_Stream7_IRQHandler
	.thumb_set DMA2_Stream7_IRQHandler,Default_Handler
	.weak	USART6_IRQHandler
	.thumb_set USART6_IRQHandler,Default_Handler
	.weak	I2C3_EV_IRQHandler
	.thumb_set I2C3_EV_IRQHandler,Default_Handler
	.weak	I2C3_ER_IRQHandler
	.thumb_set I2C3_ER_IRQHandler,Default_Handler
	.weak	OTG_HS_EP1_OUT_IRQHandler
	.thumb_set OTG_HS_EP1_OUT_IRQHandler,Default_Handler
	.weak	OTG_HS_EP1_IN_IRQHandler
	.thumb_set OTG_HS_EP1_IN_IRQHandler,Default_Handler
	.weak	OTG_HS_WKUP_IRQHandler
	.thumb_set OTG_HS_WKUP_IRQHandler,Default_Handler
	.weak	OTG_HS_IRQHandler
	.thumb_set OTG_HS_IRQHandler,Default_Handler
	.weak	DCMI_IRQHandler
	.thumb_set DCMI_IRQHandler,Default_Handler
	.weak	CRYP_IRQHandler
	.thumb_set CRYP_IRQHandler,Default_Handler
	.weak	HASH_RNG_IRQHandler
	.thumb_set HASH_RNG_IRQHandler,Default_Handler
	.weak	FPU_IRQHandler
	.thumb_set FPU_IRQHandler,Default_Handler
	.weak	UART7_IRQHandler
	.thumb_set UART7_IRQHandler,Default_Handler
	.weak	UART8_IRQHandler
	.thumb_set UART8_IRQHandler,Default_Handler
	.weak	SPI4_IRQHandler
	.thumb_set SPI4_IRQHandler,Default_Handler
	.weak	SPI5_IRQHandler
	.thumb_set SPI5_IRQHandler,Default_Handler
	.weak	SPI6_IRQHandler
	.thumb_set SPI6_IRQHandler,Default_Handler
	.weak	SAI1_IRQHandler
	.thumb_set SAI1_IRQHandler,Default_Handler
	.weak	LTDC_IRQHandler
	.thumb_set LTDC_IRQHandler,Default_Handler
	.weak	LTDC_ER_IRQHandler
	.thumb_set LTDC_ER_IRQHandler,Default_Handler
	.weak	DMA2D_IRQHandler
	.thumb_set DMA2D_IRQHandler,Default_Handler
	.weak	QSPI_IRQHandler
	.thumb_set QSPI_IRQHandler,Default_Handler

	.end
