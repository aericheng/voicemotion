# pm_flasher — vendored

This directory is a **verbatim snapshot** of the team's
`pm32f407-hk32-swd-flasher` project. We vendor it (rather than git
submodule) because:

- The upstream is private and not on a server everyone has push access to
- The contest deadline doesn't leave room for "go fix the upstream"
  round-trips when something needs to change

| Field | Value |
|---|---|
| Upstream owner | `thc1006` (per `LICENSE` copyright header) |
| Upstream repo name (best guess) | `pm32f407-hk32-swd-flasher` (private) |
| Snapshot date | 2026-05-09 |
| Snapshot method | Zip download from GitHub (`Download ZIP`); no `.git/` history |
| Upstream HEAD when snapshotted | unknown (zip didn't include git metadata) |
| License | MIT |

## Layout

```
docs/                   project's own design notes
firmware/               C source for the PM32F407 SWD-master firmware
  main.c                monolithic flasher (will refactor per upstream README)
  probe_main.c          interactive SWD probe firmware
  gpio.h                PC0 / PC2 SWD pin assignments
  target.h              PM30225V register map
  target_blob.{c,h}     payload-embedding scaffold (Slave .bin → C array)
  startup.c             minimal Cortex-M4 reset handler
  linker.ld             memory map (Flash 1 MB, SRAM 128 KB)
tools/
  build.py              cross-compile via WSL arm-none-eabi
  gen_target_blob.sh    Slave .bin → target_blob.c
  probe.py              host-side SWD probe client
  reset_pm32f407.py     ESP-style DTR/RTS reset utility
  demo_direct_drive.py  6-step BLDC commutation via SWD (no FOC)
  jlink/                J-Link Commander scripts
README.md               full wiring + flash recipe + motor demo recipe
LICENSE                 MIT
```

## How VoiceMotion uses this

| Use case | Path |
|---|---|
| Flash `slave.bin` into 5× PM30225V via Master | `firmware/main.c` + `tools/build.py` + `tools/gen_target_blob.sh` |
| Read PM30225V SRAM live (debug) | `firmware/probe_main.c` + `tools/probe.py` |
| Reset PM32F407 over USB without J-Link | `tools/reset_pm32f407.py` |
| **NOT used in production**: SWD-direct motor commutation | `tools/demo_direct_drive.py` (kept as fallback only — main path is vendor FOC, see SDD §3.3) |

## Updating

When the upstream changes and we need to re-sync:

```bash
# 1. Download fresh zip from upstream private repo (manual)
# 2. Extract over this directory:
rm -rf third_party/pm_flasher/{firmware,tools,docs,README.md,LICENSE,.gitignore}
unzip -j -d third_party/pm_flasher /path/to/pm32f407-hk32-swd-flasher-main.zip
# 3. Re-check VENDORED.md fields above (snapshot date, head)
# 4. Run any local patches you've layered on (none today, 2026-05-09)
# 5. git diff to spot upstream changes worth porting back
```

If the team eventually opens the upstream and wants this as a real
submodule:

```bash
rm -rf third_party/pm_flasher
git submodule add https://github.com/<owner>/pm32f407-hk32-swd-flasher third_party/pm_flasher
git submodule update --init --recursive
```

## Local patches (none yet)

If we ever need to patch the vendored copy and the upstream isn't ready
to take the change, record the diff here:

```
(no local patches)
```

## Why MIT lets us do this

The upstream `LICENSE` is MIT, which permits "use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of the Software"
provided the copyright notice + license is included. The `LICENSE` file
in this directory satisfies that requirement, so committing the snapshot
into our repo (which is itself under the team's chosen license, see top
of `aericheng/panjit-voicemotion`) is fine.
