# Arduino Uno as SWD programmer for PM30225V

Flash firmware onto a Panjit/Metawells PM30225V-0401 (Cortex-M0) via an
Arduino Uno (ATmega328P @ 16 MHz) acting as a dumb SWD bit-bang slave,
driven from a Python host over USB-UART.

## Why this exists

The PM30225V has no factory UART ISP bootloader — SWD is the only way to
flash it first-time. The standard J-Link EDU mini provided in the kit has
a 2×10 0.1" shrouded female header that standard Dupont wires don't fit
into directly. If you are stuck without a proper adapter, this project
turns an Arduino Uno (with 2.54 mm pitch headers that Dupont wires plug
into directly) into a one-shot SWD programmer.

**Caveats**:

- Arduino Uno is 5 V logic; PM30225V I/O absolute max is 5.8 V. Direct
  connection is within spec but close to the limit. For a one-shot
  bring-up flash this is acceptable.
- SWD clock runs at ~500 kHz. Flashing 14 KB takes ~10-20 seconds total.
- This is **not** a general-purpose debugger; no GDB server, no runtime
  inspection. Just flash + verify.

## Architecture

```
┌───────────┐   USB-UART       ┌────────────┐   2-wire SWD    ┌──────────┐
│    PC     │◄──── 115200 ─────│ Arduino Uno│◄── bit-bang ───►│   KXB    │
│  Python   │                  │   ATmega   │                 │ PM30225V │
│ flash_... │                  │ swd_slave  │                 │          │
└───────────┘                  └────────────┘                 └──────────┘
```

- **Arduino sketch** (`swd_slave/swd_slave.ino`): tight bit-bang loop
  for SWD line operations; binary UART protocol.
- **Python host** (`flash_pm30225.py`): ADI v5 DAP, CoreSight debug,
  PM30225V flash controller, Intel HEX parsing.

## Files

| File | Purpose |
|------|---------|
| `swd_slave/swd_slave.ino` | Arduino sketch |
| `flash_pm30225.py` | Python host tool (CLI) |
| `README.md` | This document |

## Hardware wiring

### Arduino Uno → KXB EVB P3 (SWD header)

```
Arduino Uno      Dupont        KXB EVB P3 (top → bottom, 4-pin silk)
-----------      ------        -------------------------------------
D9   (PB1) ────────────────── pin 2 (silk: CLK / SWCLK)
D10  (PB2) ────────────────── pin 1 (silk: DIO / SWDIO)
GND  ──────────────────────── pin 3 (silk: GND)
(nothing) ─ ─ ─ ─ ─ ─ ─ ─ ─   pin 4 (silk: VDD)  ← do NOT connect
```

### KXB EVB power (separate from SWD)

KXB must be powered independently via P1 VIN/GND. Use your existing
Arduino-Uno-as-power-breakout route:

```
9 V adapter → Arduino DC jack → Arduino VIN pin → KXB P1 VIN (top)
                                Arduino GND pin → KXB P1 GND (2nd)
```

You can use the **same Arduino** for both SWD and power, or a second
Arduino. The SWD signals use GND as reference; this GND must be common
with the KXB GND (which it already is via the power path).

## Software setup (all CLI, no Arduino IDE)

### 1. Install `arduino-cli`

**Windows** (choose one):

```powershell
winget install ArduinoSA.CLI
# or
choco install arduino-cli
```

**Linux/macOS**:

```bash
curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | sh
```

### 2. Install the AVR board core

```bash
arduino-cli core update-index
arduino-cli core install arduino:avr
```

### 3. Install Python dependencies

```bash
pip install pyserial
```

That's it. No Arduino IDE, no Segger tools, no Keil.

## Usage

### Step 1: Find your Arduino's serial port

**Windows** (PowerShell):

```powershell
Get-WMIObject Win32_SerialPort | Select-Object Name, DeviceID
# Typically COM3, COM4, etc.
```

**Linux/macOS**:

```bash
ls /dev/ttyUSB* /dev/ttyACM* 2>/dev/null
# Typically /dev/ttyUSB0 or /dev/ttyACM0
```

### Step 2: Compile and upload the slave sketch

From the `scripts/arduino_swd/` directory:

```bash
# Windows (set PORT to yours)
set PORT=COM3
arduino-cli compile --fqbn arduino:avr:uno ./swd_slave
arduino-cli upload -p %PORT% --fqbn arduino:avr:uno ./swd_slave

# Linux/macOS
PORT=/dev/ttyUSB0
arduino-cli compile --fqbn arduino:avr:uno ./swd_slave
arduino-cli upload -p $PORT --fqbn arduino:avr:uno ./swd_slave
```

Success looks like:

```
Sketch uses 3456 bytes (10%) of program storage space.
Global variables use 234 bytes (11%) of dynamic memory.
...
avrdude: ... verifying ... ... bytes of flash verified
```

### Step 3: Wire up KXB P3 + power (see "Hardware wiring" above)

### Step 4: Sanity check — read SW-DP IDCODE

```bash
python flash_pm30225.py --port COM3 --idcode
```

Expected output:

```
[*] SW-DP IDCODE: 0x0bb11477
    → Cortex-M0 (expected for PM30225V)
```

If you get `0x00000000` or `0xFFFFFFFF`, the target isn't responding — check:
- Is KXB P1 VIN truly powered (≥ 5.5 V to be safely above UVLO)?
- Are SWDIO/SWCLK wires touching the correct pins?
- Did you accidentally swap D9 and D10?

### Step 5: Flash the vendor sample

```bash
# Copy the hex from the vendor pack (adjust path as needed)
cp vendor/PM30225_pack/PM30225/PM30225V_0405BH_2R_Sample/KEIL_PRJ/Objects/PM30225_Demo.hex .

python flash_pm30225.py --port COM3 --hex PM30225_Demo.hex --verify
```

Expected output:

```
[*] SW-DP IDCODE: 0x0bb11477
[*] Halting CPU...
[*] Parsed HEX: base=0x08000000, size=14418 bytes
[*] Mass erasing flash...
[*] Programming 14418 bytes @ 0x08000000...
    7210/7210 halfwords (100.0%)
    done.
[*] Verifying...
    ✓ verify OK (3605 words / 14420 bytes)
[*] Resetting target...
    firmware should be running now.
```

### Step 6: Watch the motor spin

After reset, vendor sample ramps up FOC in `P_CONTROL_VSP` mode — the
motor should start spinning within 1-2 seconds. Output shaft speed:
~1-2 RPM (reduced by 1:125 gearbox).

## Troubleshooting

### `swd_slave not responding` on startup

Check:
- Baud rate is 115200 (must match sketch)
- Serial port matches `--port`
- Arduino was reset just before (re-open port)
- Sketch actually uploaded (re-check `arduino-cli upload` output)

### `SW-DP IDCODE: 0x00000000`

- SWDIO / SWCLK mis-wired or not making contact
- KXB VIN below UVLO (< 4.8 V) — check power path
- Dupont wire broken internally (swap for known-good wire)
- Clock speed too fast (try adding more NOPs in `clk_delay()`)

### `SW-DP IDCODE: 0xFFFFFFFF`

- No target connected at all, or SWCLK not driving
- Check Arduino D9 with a multimeter — should wiggle ~500 kHz during reset

### `ACK=FAULT` during AP operations

- Sticky error; the script clears these on FAULT but persistent FAULT
  usually means the target crashed or power dropped mid-transaction
- Power-cycle the KXB and try again

### `Mass erase error: FLASH_SR=0x00000014`

- `WRPRTERR` (bit 4) set → flash write-protected. Vendor sample is not
  typically protected, but if you previously set RDP or WRPR, you'd need
  to clear via option bytes (not implemented here).

### Flash timing looks wrong (random bytes, corrupted program)

- Clock too fast for the wiring. Add more NOPs in the sketch's
  `clk_delay()` function (currently 4 NOPs ≈ 500 kHz SWCLK). Try 8 NOPs
  for ~250 kHz if wires are long or capacitive.

## Performance

| Step | Time |
|------|------|
| IDCODE read (`--idcode`) | ~100 ms |
| Mass erase | ~100-500 ms |
| Program 14 KB vendor sample | ~15-25 seconds |
| Verify 14 KB | ~10-15 seconds |

## Extending

- **Other Cortex-M0 targets**: Flash controller register map is
  PM30225V-specific. For STM32F0/F1/GD32F0 (similar flash controller),
  change `FLASH_BASE` if needed and most code works as-is.
- **Higher SWD clock**: reduce NOPs in `clk_delay()`. ATmega328P can
  push to ~2 MHz before signal integrity problems on dupont wires
  become real.
- **Multi-chunk programming** (instead of full mass erase): Use
  `page_erase()` + `program_block()` per-page.

## References

- ARM ADI v5 (IHI0031) — Debug Interface Architecture
- ARMv6-M Architecture Reference Manual (DDI0419E) — debug chapter
- PM10225 User Manual Rev 1.0 §3.2.4, §3.3 — Flash controller
- scanlime/esp8266-arm-swd — SWD bit-bang reference
- adafruit/Adafruit_DAP — SWD host flash programming reference

## License

MIT. Compatible with the `panjit-voicemotion` project license.
