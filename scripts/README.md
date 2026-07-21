# `scripts/` — host-side tooling

Host-only utilities for the firmware. Kept separate from `src/` so the MCU
build never pulls Python or J-Link command files into Flash.

## Layout

```
scripts/
├── m0_hello.py                     # Python+keystone-engine M0 smoke (no GCC needed)
│                                     CH340 USB-ISP path; bypasses the GCC build
│                                     entirely so you can prove the chip is alive
│                                     before installing arm-none-eabi-gcc.
├── jlink_*.jlink                   # J-Link Commander script files (11)
│   ├── jlink_probe.jlink           #   Generic SWD probe of any cortex-m
│   ├── jlink_probe_pm32f407.jlink  #   PM32F407-specific probe (loads DFP)
│   ├── jlink_flash_fw_swd.jlink    #   Flash a .hex via SWD
│   ├── jlink_flash_run_read.jlink  #   Flash + go + readback verify
│   ├── jlink_verify_fw_running.jlink
│   ├── jlink_hwstatus.jlink        #   Read RCC / ports without halting CPU
│   ├── jlink_gpio_*.jlink          #   GPIO poke / read scripts (PC0/PC2 etc.)
│   └── …
├── swd_ap_readmem_via_jlink.py     # Python wrapper: read AP memory via J-Link RTT
├── swd_bitbang_via_jlink.py        # Python wrapper: bit-bang SWD ops via J-Link
├── arduino_swd/                    # Arduino-Uno-as-SWD-master fallback
│   ├── README.md                   #   Full procedure + wiring
│   ├── flash_pm30225.py            #   Driver that pushes hex via Uno
│   ├── quickstart.{bat,sh}
│   └── swd_slave/swd_slave.ino     #   Uno sketch (compile + flash to Uno first)
└── mfcc_golden/                    # Deterministic MFCC reference for KWS v0.2
    ├── __init__.py                 #   See file docstring for the upstream-divergence note
    └── generate.py                 #   Refresh tests/python/fixtures/goldens/*.npy
```

Pytest suites that exercise this code live in `tests/python/`. The
`tests/python/conftest.py` adds both `scripts/` and `src/ml/` to `sys.path`
so `from mfcc_golden.generate import …` and
`from voicemotion_kws.config import …` both resolve under pytest.

## Setup (one-off)

The MFCC golden generator and the cross-layer contract tests need:

```bash
pip install --user numpy librosa pytest
```

Already-pinned versions live in `src/ml/requirements.txt`
(`librosa==0.10.2`, `numpy==1.26.4`).

The J-Link scripts need J-Link Commander (Segger ships it bundled with
J-Link Software and Documentation Pack). The Arduino-as-SWD fallback
needs `arduino-cli` and an Uno R3.

## MFCC golden reference

Run all tests:

```bash
python -m pytest tests/python/ -v
```

Regenerate the committed `.npy` goldens after a deliberate change to
`src/ml/voicemotion_kws/{config,mfcc}.py`. `scripts/` is intentionally
**not** a Python package (no top-level `scripts/__init__.py`), so
explicit `PYTHONPATH` is required:

```bash
# Linux / macOS:
PYTHONPATH="scripts:src/ml" python -m mfcc_golden.generate \
    --out-dir tests/python/fixtures/goldens

# Windows (semicolon path separator):
PYTHONPATH="scripts;src/ml" python -m mfcc_golden.generate \
    --out-dir tests/python/fixtures/goldens
```

The goldens are tracked (small `.npy` files), so a refresh shows up as a
diff in `git status` — review the diff to confirm the change was
intentional, then commit alongside whatever pipeline change triggered it.

## J-Link probe + flash

For PM32F407 main-controller debugging:

```bash
JLinkExe -CommanderScript scripts/jlink_probe_pm32f407.jlink
```

For PM30225V driver-board debugging (after the vendor pack extraction step
described in root `README.md` §5B / `docs/05_toolchain/external_deps.md` —
`CLAUDE.md`, referenced here originally, is an internal dev note not
included in this public repo):

```bash
JLinkExe -CommanderScript scripts/jlink_probe.jlink \
    -Device PM30225 -If SWD -Speed 4000
```

The GPIO poke / read scripts are useful when validating a board comes up
correctly before flashing real firmware. See each `.jlink` file's leading
comments for the specific check.

## Arduino-as-SWD fallback

If you don't have a J-Link EDU available, an Arduino Uno R3 can drive
the SWD lines well enough to push a small `.hex` to the PM30225. Slow
(~30 s for 14 KB), but bench-debugged. See `arduino_swd/README.md` for
the full wiring + procedure.

## M0 smoke without GCC

`m0_hello.py` uses keystone-engine to assemble a tiny Thumb stub in
Python and ship it via the CH340 ISP path. Useful for "is the chip alive
at all?" before the toolchain is installed. **Not** a substitute for the
real firmware build under `src/controller/hello/` — that path requires
arm-none-eabi-gcc and the PM32F407 vendor pack extracted into `vendor/`.
