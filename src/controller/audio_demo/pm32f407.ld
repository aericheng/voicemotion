/*
 * pm32f407.ld — GNU linker script for PM32F407ZGT7
 * (Cortex-M4F @ 168 MHz, 1 MB Flash @ 0x08000000, 192 KB SRAM @
 * 0x20000000, 64 KB CCM @ 0x10000000).
 *
 * Memory map sources: docs/03_pm32f407/datasheet.md + PM32F40x 用戶
 * 手冊 §memory-organization + CMSIS 5 GCC linker reference.
 *
 * Budget (issue #7):
 *   Stack: 8 KB (0x2000) at top of SRAM. Oversize vs vendor's 2 KB to
 *          cover TFLM call depths + audio DMA double-buffer. SDD §4.2
 *          allocates 8 KB.
 *   Heap:  2 KB (0x0800). newlib's _sbrk consumes this for malloc /
 *          printf floats. Kept small because the project prefers
 *          statically-sized buffers.
 *
 * Symbol contract with startup_pm32f407.S:
 *   _estack   — top of SRAM (SP loaded from here at reset)
 *   _sidata   — .data load address (in Flash)
 *   _sdata    — .data run address  (in SRAM)
 *   _edata    — end of .data in SRAM
 *   _sbss     — start of .bss in SRAM
 *   _ebss     — end of .bss in SRAM
 *
 * CCM is declared as a separate region so future code can explicitly
 * place fast-access buffers there via __attribute__((section(".ccm"))).
 * DMA cannot access CCM — never put DMA buffers in .ccm.
 */

/* Program entry (matches the .global symbol in startup_pm32f407.S). */
ENTRY(Reset_Handler)

/* Top of SRAM — stack grows downwards from here. 192 KB SRAM region
 * starts at 0x20000000, so _estack = 0x20000000 + 0x30000 = 0x20030000.
 */
_estack = ORIGIN(SRAM) + LENGTH(SRAM);

/* Stack / heap budgets. Changing these requires re-measuring under a
 * realistic worst-case call chain (MFCC → TFLM invoke → hand_control). */
_Min_Heap_Size  = 0x0800;   /* 2 KB */
_Min_Stack_Size = 0x2000;   /* 8 KB */

MEMORY
{
    FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 1024K
    SRAM  (rwx) : ORIGIN = 0x20000000, LENGTH = 192K
    CCM   (rw)  : ORIGIN = 0x10000000, LENGTH = 64K
}

SECTIONS
{
    /* -- Vector table must sit at the very start of Flash. -- */
    .isr_vector :
    {
        . = ALIGN(4);
        KEEP(*(.isr_vector))
        . = ALIGN(4);
    } >FLASH

    /* -- Code + read-only data. -- */
    .text :
    {
        . = ALIGN(4);
        *(.text)           /* .text sections (code) */
        *(.text*)          /* compiler-generated .text.* for each fn */
        *(.glue_7)         /* ARM↔Thumb glue */
        *(.glue_7t)
        *(.eh_frame)
        KEEP (*(.init))
        KEEP (*(.fini))
        . = ALIGN(4);
        _etext = .;        /* end of .text marker for _sidata computation */
    } >FLASH

    .rodata :
    {
        . = ALIGN(4);
        *(.rodata)
        *(.rodata*)
        . = ALIGN(4);
    } >FLASH

    /* -- ARM EHABI exception tables. newlib may refer to these even
     * with -fno-exceptions; kept small. --
     */
    .ARM.extab :
    {
        *(.ARM.extab* .gnu.linkonce.armextab.*)
    } >FLASH

    .ARM :
    {
        __exidx_start = .;
        *(.ARM.exidx*)
        __exidx_end = .;
    } >FLASH

    /* -- Pre-init / init / fini arrays (for __libc_init_array). -- */
    .preinit_array :
    {
        PROVIDE_HIDDEN (__preinit_array_start = .);
        KEEP (*(.preinit_array*))
        PROVIDE_HIDDEN (__preinit_array_end = .);
    } >FLASH

    .init_array :
    {
        PROVIDE_HIDDEN (__init_array_start = .);
        KEEP (*(SORT(.init_array.*)))
        KEEP (*(.init_array*))
        PROVIDE_HIDDEN (__init_array_end = .);
    } >FLASH

    .fini_array :
    {
        PROVIDE_HIDDEN (__fini_array_start = .);
        KEEP (*(SORT(.fini_array.*)))
        KEEP (*(.fini_array*))
        PROVIDE_HIDDEN (__fini_array_end = .);
    } >FLASH

    /* -- .data: initial values in Flash (LMA), copied to SRAM (VMA). -- */
    _sidata = LOADADDR(.data);
    .data :
    {
        . = ALIGN(4);
        _sdata = .;        /* .data VMA start (used by startup copy loop) */
        *(.data)
        *(.data*)
        . = ALIGN(4);
        _edata = .;        /* .data VMA end   (used by startup copy loop) */
    } >SRAM AT> FLASH

    /* -- Opt-in CCM placement. DMA cannot touch CCM; only use for CPU-
     *    local fast buffers (MFCC working memory, TFLM activations, etc.). --
     */
    .ccm (NOLOAD) :
    {
        . = ALIGN(4);
        _sccm = .;
        *(.ccm)
        *(.ccm*)
        . = ALIGN(4);
        _eccm = .;
    } >CCM

    /* -- .bss: zero-initialised, zeroed by startup. -- */
    .bss :
    {
        . = ALIGN(4);
        _sbss = .;
        __bss_start__ = _sbss;
        *(.bss)
        *(.bss*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
        __bss_end__ = _ebss;
    } >SRAM

    /* -- Heap + stack check. Linker verifies there's room without
     *    actually producing output bytes (NOLOAD).
     */
    ._user_heap_stack :
    {
        . = ALIGN(8);
        PROVIDE ( end = . );
        PROVIDE ( _end = . );
        . = . + _Min_Heap_Size;
        . = . + _Min_Stack_Size;
        . = ALIGN(8);
    } >SRAM

    /* -- Discard DWARF-generated junk we don't need on the target. -- */
    /DISCARD/ :
    {
        libc.a ( * )
        libm.a ( * )
        libgcc.a ( * )
    }

    /* Standard ARM linker script sections — preserve for debug. */
    .ARM.attributes 0 : { *(.ARM.attributes) }
}
