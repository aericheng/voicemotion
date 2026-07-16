#!/usr/bin/env bash
#
# Apply panjit-voicemotion local patches to the vendor source tree.
# Run this once after every fresh extraction of vendor/PM32F407_pack/.
# The script is idempotent — running it twice is safe.
#
# Usage:
#   ./patches/apply_vendor_patches.sh
#   ./patches/apply_vendor_patches.sh /custom/path/to/PM32F407_pack
#
# Patches applied:
#   1. pm32f4xx_def.h — make PUTCHAR_PROTOTYPE resolve to fputc on ARMCLANG (AC6).
#      Vendor's `#ifdef __GNUC__` is too broad because ARMCLANG also defines
#      __GNUC__ for Clang compatibility. The Arm C library retargets through
#      fputc(), not __io_putchar(), so the vendor default is orphaned and
#      printf() hangs on first call via semihosting BKPT 0xAB → HardFault.
#      Verified 2026-04-20 on PM32F407 M4 EVB v1.0 with MDK 5.37 / AC6 v6.18.
#      Affects all 19 vendor example projects that rely on the __weak default
#      PUTCHAR_PROTOTYPE defined in Boards/Board_PM32F407ZGT6_EVAL/pm32f4xx_eval.c.

set -euo pipefail

VENDOR_ROOT="${1:-vendor/PM32F407_pack}"
if [ ! -d "$VENDOR_ROOT" ]; then
    echo "ERROR: vendor tree not found at '$VENDOR_ROOT'"
    echo "Usage: $0 [vendor-root]"
    exit 1
fi

# -----------------------------------------------------------------------------
# Patch 1: pm32f4xx_def.h — PUTCHAR_PROTOTYPE conditional
# -----------------------------------------------------------------------------
DEF_H="$VENDOR_ROOT/Libraries/CMSIS/PM32F4xx/Include/pm32f4xx_def.h"

if [ ! -f "$DEF_H" ]; then
    echo "ERROR: $DEF_H not found"
    exit 1
fi

if grep -q '!defined(__ARMCC_VERSION)' "$DEF_H"; then
    echo "[SKIP] already patched: $DEF_H"
else
    # One-line replacement — the exact literal '#if defined __GNUC__' appears
    # twice in the file (lines ~32 and ~56). We only want to change the second
    # occurrence (the PUTCHAR_PROTOTYPE block). Use awk for a single-occurrence
    # match gated on the following line.
    awk '
        /^#if defined __GNUC__$/ && !done && peek ~ /PUTCHAR_PROTOTYPE|small printf/ {
            print "#if defined(__GNUC__) && !defined(__ARMCC_VERSION)"
            done = 1
            next
        }
        { lines[NR] = $0 }
        NR > 1 { print lines[NR-1]; peek = $0 }
        END { print lines[NR] }
    ' "$DEF_H" > "$DEF_H.tmp"

    # The awk trick above is awkward — simpler approach: replace the block via
    # pattern match on the comment line (which is unique to the printf block).
    python3 - "$DEF_H" <<'PY'
import sys, io
path = sys.argv[1]
with open(path, "rb") as f:
    data = f.read()
text = data.decode("utf-8")

old = "#if defined __GNUC__\n  /* With GCC/RAISONANCE, small printf (option LD Linker->Libraries->Small printf\n     set to 'Yes') calls __io_putchar() */"
new = """#if defined(__GNUC__) && !defined(__ARMCC_VERSION)
  /* Real GCC / RAISONANCE only. ARMCLANG (AC6) also defines __GNUC__ for Clang
     compatibility, but its Arm C library retargets through fputc, NOT
     __io_putchar, so AC6 must fall into the ARMCC branch below. */"""

if old not in text:
    # try CRLF variant
    old_crlf = old.replace("\n", "\r\n")
    new_crlf = new.replace("\n", "\r\n")
    if old_crlf in text:
        text = text.replace(old_crlf, new_crlf, 1)
    else:
        sys.exit("ERROR: expected PUTCHAR_PROTOTYPE block not found — vendor source may have changed shape")
else:
    text = text.replace(old, new, 1)

with open(path, "wb") as f:
    f.write(text.encode("utf-8"))
PY
    rm -f "$DEF_H.tmp"
    echo "[OK] patched: $DEF_H"
fi

echo ""
echo "All patches applied. Rebuild your Keil project to pick up the changes."
