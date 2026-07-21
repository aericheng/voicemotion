# `hello` — PM32F407 M0e smoke test

Minimum viable firmware to prove the full toolchain works end-to-end:

- `arm-none-eabi-gcc 15.2.Rel1` compiles our C against vendor CMSIS headers
- `startup_pm32f407.S` (from branch `m0e-startup-ld`, merged into main; that branch lived on the original private team repo, not published here) hands control to `main`
- `pm32f407.ld` places code / data in the right memory regions
- `pyocd flash` via J-Link writes the image to a PM32F407 EVB
- USART1 prints `hello panjit` and blue LED D48 blinks every ~500 ms

Once this works, every subsequent milestone (I²S DMA, MFCC, KWS, PWM) has a known-good baseline to diff against.

## Scope split (P1 vs P3) — **both landed on main**

| File | Shipped via |
|---|---|
| `Makefile` | PR #11 `m0e-hello-firmware-scaffold` (closes #5) |
| `main.c` | same |
| `README.md` | same |
| `startup_pm32f407.S` | PR #44 (closes #7) — landed 2026-04-17 |
| `pm32f407.ld` | PR #44 (closes #7) — landed 2026-04-17 |

`make all` has been working since PR #44 merged. The `m0e-startup-ld` branch on origin is kept as historical reference but will be pruned in a future cleanup.

## Pinout (verified against the vendor EVB schematic sheet 10 / HMI — `docs/03_pm32f407/m4_evb_sheet10_hmi.md`, not published in this public repo)

- **PC3** — blue LED `D48`, direct drive through R18 = 1 kΩ. GPIO output.
- **PA9** — USART1_TX, AF7, 115200 8N1. Routed through the EVB's USB-UART bridge.

## Clock

Intentionally lazy: no `SystemInit`, no PLL config. After reset we're on HSI @ 16 MHz driving everything. Fine for LED blink + 115200 baud UART. A proper 168 MHz `clock_init` lands with M1 WM8978 bring-up.

## Build

```sh
# Verify Makefile + main.c compile (works TODAY without P3 files)
make compile-check

# Full build (startup.S + .ld landed in PR #44 on main)
make

# Size report
make size
```

## Flash + verify

```sh
# Via pyOCD + J-Link (preferred, see issue #3)
make flash

# UART terminal (another shell)
minicom -b 115200 -D /dev/ttyUSB0     # or: screen /dev/ttyUSB0 115200
```

Expected on the terminal:

```
hello panjit
...............
```

Blue LED D48 toggles at ~1 Hz.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `arm-none-eabi-gcc: command not found` | Run `source /etc/profile.d/arm-gnu-toolchain.sh` or start a fresh shell |
| `Error: startup_pm32f407.S missing` | Should not happen on current main (PR #44 landed). If you're on an older branch, `git checkout main -- src/controller/hello/startup_pm32f407.S src/controller/hello/pm32f407.ld` |
| `Error: vendor extraction missing` | Extract the 強茂 (Panjit/Metawells) vendor packs under `vendor/` — see root `README.md` §5B and `docs/05_toolchain/external_deps.md` (CLAUDE.md, referenced here originally, is an internal dev note not included in this public repo) |
| LED doesn't blink | PC3 pin verified? Hit reset on the EVB? |
| No UART output | USB-UART bridge driver on host OK? Baud 115200? Correct COM port? J7 jumper for USART1 routing set? |
| UART garbage | Clock not actually at HSI 16 MHz? Check with scope on PA9; baud rate error is ~0.16 % at 115200 |

## Next after this works

- **M1 (2026-04-18)**: port vendor `bsp_wm8978.c`, bring up I²S2 DMA
- **M2 (2026-04-19)**: CMSIS-DSP MFCC with PC-golden reference
- **M3 (2026-04-24)**: TFLM on-target inference
