#!/usr/bin/env bash
#
# quickstart.sh — one-shot build/upload/flash for Arduino SWD flasher.
#
# Usage:
#   PORT=/dev/ttyUSB0 ./quickstart.sh            # full pipeline
#   PORT=COM3 ./quickstart.sh idcode             # just verify connection
#   PORT=COM3 ./quickstart.sh verify-only        # skip flash, just verify
#
# Environment variables:
#   PORT       — Arduino serial port (required)
#   HEX        — path to HEX file (default: ./PM30225_Demo.hex)
#   SKIP_BUILD — if set, skip arduino-cli compile/upload
#

set -euo pipefail

PORT="${PORT:?set PORT (e.g. COM3 or /dev/ttyUSB0)}"
HEX="${HEX:-./PM30225_Demo.hex}"
STAGE="${1:-full}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$script_dir"

check_tool() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "Missing tool: $1" >&2
        echo "Install hints in README.md" >&2
        exit 1
    fi
}

check_tool arduino-cli
check_tool python

if [ -z "${SKIP_BUILD:-}" ]; then
    echo "[1/3] Compiling Arduino sketch..."
    arduino-cli compile --fqbn arduino:avr:uno ./swd_slave

    echo "[2/3] Uploading to $PORT..."
    arduino-cli upload -p "$PORT" --fqbn arduino:avr:uno ./swd_slave

    # Let Arduino finish booting before talking to it.
    sleep 2
fi

case "$STAGE" in
    idcode)
        python flash_pm30225.py --port "$PORT" --idcode
        ;;
    erase)
        python flash_pm30225.py --port "$PORT" --erase-only
        ;;
    verify-only)
        [ -f "$HEX" ] || { echo "HEX file not found: $HEX"; exit 1; }
        python flash_pm30225.py --port "$PORT" --hex "$HEX" --verify-only
        ;;
    full|*)
        [ -f "$HEX" ] || { echo "HEX file not found: $HEX"; exit 1; }
        echo "[3/3] Flashing + verify $HEX..."
        python flash_pm30225.py --port "$PORT" --hex "$HEX" --verify
        ;;
esac

echo "Done."
