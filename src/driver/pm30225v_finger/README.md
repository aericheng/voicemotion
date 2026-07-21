# PM30225V-side firmware patch: UART telemetry TX (issue #8)

> **Status: encoder layer landed + host-tested. On-target UART integration is
> a manual Keil-project patch; see §Integration below.**

The VoiceMotion design (ADR-003) has five PM30225V KXB EVBs — one per finger —
each streaming a 6-byte telemetry frame at ~100 Hz over UART1 to the
PM32F407 main controller. The frame layout (ADR-003):

```
byte   field
 0     0xAA  header
 1..2  ibus  (big-endian, uint16 raw ADC counts)
 3..4  spd   (big-endian, uint16 abs(LIB_OB_MOTOR_SPD))
 5     XOR of bytes 1..4
```

## What lives here

```
src/driver/pm30225v_finger/
├── pm30225v_telemetry_tx.h        ARMCC-portable header (host-compatible)
├── pm30225v_telemetry_tx.c        encoder — bit-parity w/ controller ref
├── pm30225v_telemetry_on_target.c ARMCC-only UART1 glue (gated by __CC_ARM)
└── README.md                      this file
```

The encoder (`pm30225v_telemetry_tx.c`) is pure C11 and host-tested by
`tests/test_pm30225v_telemetry_tx.c` (16 cases — bit-parity against the
ADR-003 reference across every payload corner). The target-only glue
(`pm30225v_telemetry_on_target.c`) is gated behind `#if defined(__CC_ARM)`
so the host Unity build doesn't drag vendor HAL headers in.

## Integration into the vendor Keil project

One PM30225V KXB EVB per finger. Repeat for each of the 5 boards:

### 1. Copy the two encoder files into the vendor project

★ 2026-04-25 更新：For KXB EVB, copy into the **standalone Q_Example** folder (ADC channels match KXB wiring). Main-pack V_Sample / Q_Sample trigger UVP fault on KXB — see `docs/04_vendor_pack/packs_audit.md` §3 (internal team doc, not published in this public repo).

```
PM30225V-0401/PM30225V pack包和例程/PM30225Q_0405B_2R_Example/APP/C/
    pm30225v_telemetry_tx.c               ← copy from this repo
    pm30225v_telemetry_on_target.c        ← copy from this repo
PM30225V-0401/PM30225V pack包和例程/PM30225Q_0405B_2R_Example/APP/H/
    pm30225v_telemetry_tx.h               ← copy from this repo
```

### 2. Add the two `.c` files to the Keil Project Window

`Project → Manage → Project Items → APP/C group → Add Files...` select
both `.c` files. Re-scan dependencies (F5).

### 3. Initialise UART1 at 115200 8N1, TX-only

In `APP/C/user_app_main.c` → `main()` init section, after
`PM30225_MC_Init()` but before the FOC kick-off:

> **⚠ VERIFY REGISTER NAMES AGAINST `BSP_DRV/inc/board.h`.** The snippet
> below uses STM32-style macros (`REG_GPIO_B_MODER`, `REG_USART1_BRR`,
> …) as placeholders. The real PM30225 peripheral names may differ
> (e.g. `GPIOB->MODER` or `USART1->CR1`). Do NOT flash blindly —
> cross-check every identifier against the vendor header first.

```c
/* UART1 telemetry TX init (issue #8). 115200 8N1, TX-only.
 * BRR = SystemCoreClock / baud; on a 64 MHz PM30225 core,
 * 64_000_000 / 115_200 ≈ 556 (0.1 % baud error — within 8N1 tolerance). */
REG_GPIO_A_MODER |= (2U << (2 * 0));           /* PA0 -> AF */
REG_GPIO_A_AFR[0] |= (PA0_UART1_TX_AF << 0);   /* PA0 AF = USART1_TX (check board.h for the AF number) */
REG_USART1_BRR = (SystemCoreClock / 115200U);  /* ≈ 556 on 64 MHz */
REG_USART1_CR1 = REG_USART_CR1_UE_Msk | REG_USART_CR1_TE_Msk;
```

**Pin choice:** `PA0` is the canonical UART1_TX pad on PM30225 QFN32
(datasheet §pin-mux, and the KXB schematic lists PA0 as the UART1_TX
alternate function on QFN pin 29; SDD §9 UART table routes the same
pin to PM32F407 UART4_RX). The matching header pad on the KXB EVB
silk is `P1 Pin3` ("UART1_TX", per `docs/02_pm30225/kxb_evb_schematic.md`
— vendor EVB schematic, not published in this public repo).

> **⚠ PA0 conflicts.** On PM30225V, PA0 also carries `Hall_A`,
> `AD_CH5`, `CMP1_P1`, and `PGA1_PB2`. The default vendor sample uses
> sensorless BEMF FOC so PA0 is free for UART1_TX, but if a teammate
> has enabled Hall-mode FOC (`MC_Parameter_M0.h` → `HALL_MODE`) or the
> ADC input on PA0, the UART init will silently steal the pin. Check
> `MC_Parameter_M0.h` + `config.h` before applying this patch.

### 4. Call the telemetry tick at the UserControlMode() tail

In `APP/C/user_app_sub.c` → `UserControlMode()`, last thing before
returning:

```c
void UserControlMode(void) {
    /* ... existing FOC loop ... */

    /* ADR-003 telemetry emit. Blocking per-byte wait-for-TXE, but
     * within budget: 6 bytes @ 115200 baud = ~520 µs, well under a
     * 10 ms UserControlMode() tick. If your vendor config calls
     * UserControlMode() at a higher rate (e.g. 20 kHz inside the FOC
     * ISR) the budget no longer holds — switch to a ring-buffer drain
     * in the slower task before enabling this. See
     * pm30225v_telemetry_on_target.c. */
    pm30225v_telemetry_tick();
}
```

Include the header at the top of `user_app_sub.c` so the prototype
comes from the single authoritative declaration — a hand-rolled
`extern void` would hide signature drift from the compiler:

```c
#include "pm30225v_telemetry_tx.h"
```

`pm30225v_telemetry_tick()` is gated behind `__CC_ARM` in the header,
so host test builds still compile cleanly.

### 5. Per-finger artifact naming (FINGER_ID)

All 5 boards flash the same binary except for the FINGER_ID compile
define. In `Project → Options → C/C++ → Preprocessor Symbols`:

```
Board for thumb:   FINGER_ID=0
Board for index:   FINGER_ID=1
Board for middle:  FINGER_ID=2
Board for ring:    FINGER_ID=3
Board for pinky:   FINGER_ID=4
```

Rename the produced `.axf` / `.hex` after each build (thumb.axf,
index.axf, ...) so you don't cross-flash by accident. FINGER_ID is
available to any application code that wants to print / log it; it is
deliberately **not** part of the 6-byte wire frame — the PM32F407 side
identifies which finger sent a frame by which UART RX line it arrived
on (see proposal §7 UART wiring).

## Bench-smoke checklist

After flashing one board (before moving to the other 4):

- [ ] `minicom -b 115200 -D /dev/ttyUSB0` → see non-stop 6-byte frames
      (equivalent: `screen /dev/ttyUSB0 115200`; both match the
      invocation style used elsewhere in this repo's docs)
- [ ] First byte of every frame is `0xAA`
- [ ] Checksum byte matches `byte[1] ^ byte[2] ^ byte[3] ^ byte[4]`
- [ ] With motor idle: `ibus` near zero, `spd` near zero
- [ ] Spin the motor by hand: `spd` increases, sign-agnostic (we emit abs)
- [ ] Frame rate ≈ 100 Hz (count frames for 1 s against `/dev/ttyUSB0`)

## Why the encoder is duplicated from controller/logic

The controller side (`src/controller/logic/telemetry_packet.c`) runs
under GCC and is host-testable with 10 Unity tests (PR #1). The driver
side runs under Keil ARMCC, which enforces the PM30225V closed-lib ABI
(see ADR-001), so the controller's object files are not ABI-compatible.
The bit-parity test suite (`tests/test_pm30225v_telemetry_tx.c`) locks
the two implementations byte-for-byte — any drift trips CI.
