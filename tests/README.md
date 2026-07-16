# Host-side TDD harness

All pure-C logic modules under `src/controller/logic/` are unit-tested on the
build host (system `gcc`), independent of the Cortex-M4F firmware build. This
is the fastest feedback loop we have in a 36-hour sprint.

## Run the suite

```sh
cd tests
make test      # compile + run every test_*.c
make clean     # wipe build/
```

Exit status is non-zero if any suite fails, so this is CI-safe.

## Add a new test

1. Create `src/controller/logic/<name>.{c,h}` — pure C, **no** hardware includes
   (no CMSIS, no StdPeriph, no register addresses). If you need hardware state,
   pass it in as an argument.
2. Create `tests/test_<name>.c` with Unity cases. Follow the existing
   `test_telemetry_packet.c` layout (`setUp` / `tearDown` / `main` with
   `UNITY_BEGIN` / `RUN_TEST` / `UNITY_END`).
3. Append `<name>` to the `TESTS` list in `tests/Makefile`.
4. `make test` — RED first, then implement until GREEN.

## What lives where

```
tests/
├── Makefile                      host build (system gcc)
├── README.md                     this file
├── unity/                        Unity v2.6.0, vendored (MIT)
├── test_telemetry_packet.c       ← ADR-003 PM30225V telemetry frame
└── build/                        gitignored, rm -rf safe
```

## Why not Ceedling / CMock / cmocka

- Ceedling wants Ruby, extra install step, one more thing to break at hour 30.
- CMock / fff.h are useful once we mock hardware; today's logic layer is pure,
  so we don't need mocks yet.
- cmocka is fine but heavier than Unity for our scope.

Revisit when we add modules that depend on timers or DMA callbacks — at that
point fff.h-based fakes are the natural next step.
