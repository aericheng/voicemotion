#!/usr/bin/env python3
"""
SWD bit-bang to PM30225V via J-Link remote GPIO control of PM32F407.

Wiring confirmed 2026-04-22 by J-Link GPIO test + multimeter:
  PM32F407 PC0  →  KXB P3 Pin 1 (SWDIO)
  PM32F407 PC2  →  KXB P3 Pin 2 (SWCLK)

Strategy:
  1. Halt PM32F407 CPU (J-Link 'h')
  2. For each SWD clock cycle, issue J-Link GPIO register writes to manipulate PC0/PC2
  3. For read bits, issue J-Link IDR read to sample SWDIO
  4. Parse J-Link log to extract ACK + DATA bits, reconstruct DP IDCODE
  5. Expected IDCODE = 0x0BB11477 (ARM Cortex-M0 SW-DP)
"""
import subprocess
import re
import sys
import os

JLINK = r"C:\Keil_v5\ARM\Segger\JLink.exe"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CMD_FILE = os.path.join(SCRIPT_DIR, "..", "logs", "jlink_swd_bitbang.jlink")
LOG_FILE = os.path.join(SCRIPT_DIR, "..", "logs", "jlink_swd_bitbang.log")

# PM32F407 register addresses (STM32F407 compatible)
GPIOC_MODER = 0x40020800
GPIOC_IDR   = 0x40020810
GPIOC_ODR   = 0x40020814
GPIOC_BSRR  = 0x40020818

# PC0 bit positions in BSRR:
#   set PC0:   bit 0  (BSRR value 0x00000001)
#   reset PC0: bit 16 (BSRR value 0x00010000)
# PC2 bit positions in BSRR:
#   set PC2:   bit 2  (BSRR value 0x00000004)
#   reset PC2: bit 18 (BSRR value 0x00040000)

def bsrr(swclk, swdio):
    """Build BSRR value that sets SWCLK (PC2) and SWDIO (PC0) atomically."""
    v = 0
    v |= 0x00000001 if swdio else 0x00010000
    v |= 0x00000004 if swclk else 0x00040000
    return v

def bsrr_swclk_only(swclk):
    """Build BSRR value touching only SWCLK (PC2), leaving PC0 untouched (for read phase)."""
    return 0x00000004 if swclk else 0x00040000

MODER_BOTH_OUT = 0x00000011  # PC0 output, PC2 output
MODER_PC0_IN   = 0x00000010  # PC0 input  (for read), PC2 output

cmds = []

def w4(addr, val):
    cmds.append(f"w4 0x{addr:08X}, 0x{val:08X}")

def read_idr():
    cmds.append(f"mem32 0x{GPIOC_IDR:08X}, 1")

def write_bit(bit_val):
    """Emit one SWD write bit cycle: SWCLK low with SWDIO set, then SWCLK high."""
    w4(GPIOC_BSRR, bsrr(swclk=0, swdio=bit_val))
    w4(GPIOC_BSRR, bsrr(swclk=1, swdio=bit_val))

def read_bit():
    """Emit one SWD read bit cycle: toggle SWCLK, then read IDR."""
    w4(GPIOC_BSRR, bsrr_swclk_only(swclk=0))
    w4(GPIOC_BSRR, bsrr_swclk_only(swclk=1))
    read_idr()

# --- Build the full SWD sequence ---

# Halt CPU so PM32F407 firmware doesn't interfere
cmds.append("h")

# Ensure GPIOC clock enabled (should already be from earlier tests)
w4(0x40023830, 0xFFFFFFFF)

# Configure PC0 output, PC2 output
w4(GPIOC_MODER, MODER_BOTH_OUT)

# Idle baseline: SWCLK low, SWDIO high
w4(GPIOC_BSRR, bsrr(swclk=0, swdio=1))

# --- Phase 1: Line reset (≥50 HIGH with clocks). Use 60 for safety. ---
for _ in range(60):
    write_bit(1)

# --- Phase 2: JTAG-to-SWD switch sequence. 16 bits of 0xE79E, LSB first ---
SWITCH_MAGIC = 0xE79E
for i in range(16):
    bit = (SWITCH_MAGIC >> i) & 1
    write_bit(bit)

# --- Phase 3: Line reset again (≥50 HIGH) ---
for _ in range(60):
    write_bit(1)

# --- Phase 4: Idle bits (≥2, use 4) ---
for _ in range(4):
    write_bit(0)

# --- Phase 5: Request byte = 0xA5 = Read DP IDCODE ---
# LSB first: Start=1, APnDP=0, RnW=1, A[2]=0, A[3]=0, Parity=1, Stop=0, Park=1
REQUEST = 0xA5
for i in range(8):
    bit = (REQUEST >> i) & 1
    write_bit(bit)

# --- Phase 6: Switch PC0 to input. NO explicit TRN clock — HK32 target drives ---
# --- ACK[0] immediately on first read clock (confirmed empirically 2026-04-22:    ---
# --- explicit TRN caused 1-cycle shift, read ACK[0] as TRN, lost IDCODE bit 0).   ---
w4(GPIOC_MODER, MODER_PC0_IN)

# --- Phase 7: Read 3 ACK bits (LSB first) ---
ACK_READ_COUNT = 3
for _ in range(ACK_READ_COUNT):
    read_bit()

# --- Phase 8: Read 32 DATA bits (LSB first) = IDCODE ---
DATA_READ_COUNT = 32
for _ in range(DATA_READ_COUNT):
    read_bit()

# --- Phase 9: Read 1 parity bit ---
read_bit()

# --- Phase 10: Turnaround back to output + final idle ---
w4(GPIOC_BSRR, bsrr_swclk_only(swclk=0))
w4(GPIOC_BSRR, bsrr_swclk_only(swclk=1))
w4(GPIOC_MODER, MODER_BOTH_OUT)

# Final idle with SWDIO low
for _ in range(8):
    write_bit(0)

cmds.append("q")

# --- Write the command file ---
os.makedirs(os.path.dirname(CMD_FILE), exist_ok=True)
with open(CMD_FILE, "w") as f:
    f.write("\n".join(cmds) + "\n")

print(f"[*] Generated {len(cmds)} J-Link commands in {CMD_FILE}", flush=True)

# --- Run J-Link ---
print(f"[*] Running J-Link (this may take ~30-60 seconds due to command count)...", flush=True)
result = subprocess.run(
    [JLINK, "-device", "STM32F407ZG", "-if", "SWD", "-speed", "1000",
     "-autoconnect", "1", "-CommandFile", CMD_FILE],
    capture_output=True, text=True, timeout=300
)

# Save log
with open(LOG_FILE, "w") as f:
    f.write(result.stdout)
    f.write("\n--- STDERR ---\n")
    f.write(result.stderr)

print(f"[*] J-Link log saved to {LOG_FILE}", flush=True)

# --- Parse IDR readings from log ---
mem_readings = []
for line in result.stdout.splitlines():
    m = re.search(r"40020810\s*=\s*([0-9A-Fa-f]+)", line)
    if m:
        mem_readings.append(int(m.group(1), 16))

expected_reads = ACK_READ_COUNT + DATA_READ_COUNT + 1  # 3 + 32 + 1 = 36
print(f"[*] Captured {len(mem_readings)} IDR readings (expected {expected_reads})", flush=True)

if len(mem_readings) < expected_reads:
    print(f"[!] Not enough readings. Last 40 lines of J-Link stdout:")
    for line in result.stdout.splitlines()[-40:]:
        print(f"    {line}")
    sys.exit(1)

# Extract SWDIO (bit 0 of PC0 = bit 0 of IDR)
# First 3 = ACK, next 32 = DATA (LSB first), last 1 = parity
ack_bits = [mem_readings[i] & 1 for i in range(3)]
data_bits = [mem_readings[3 + i] & 1 for i in range(32)]
parity_bit = mem_readings[35] & 1

ack_value = ack_bits[0] | (ack_bits[1] << 1) | (ack_bits[2] << 2)

idcode = 0
for i, b in enumerate(data_bits):
    idcode |= (b << i)

# Compute expected parity
computed_parity = 0
for b in data_bits:
    computed_parity ^= b

print()
print("=" * 60)
print(f"  ACK raw bits  (LSB→MSB): {ack_bits}")
print(f"  ACK value     = 0b{ack_value:03b} = 0x{ack_value:X}")
print(f"  Expected OK   = 0b001 (0x1)  — standard ARM SW-DP")
print(f"  HK32 alt OK   = 0b100 (0x4)  — per PM10225 UM §22.4.2 rumor")
print()
print(f"  IDCODE raw bits (LSB→MSB): {data_bits}")
print(f"  IDCODE        = 0x{idcode:08X}")
print(f"  Expected      = 0x0BB11477   (ARM Cortex-M0 SW-DP v1)")
print(f"  Match?        = {'[YES]' if idcode == 0x0BB11477 else '[NO]'}")
print()
print(f"  Parity bit received  = {parity_bit}")
print(f"  Parity bit computed  = {computed_parity}")
print(f"  Parity match?        = {'[YES]' if parity_bit == computed_parity else '[NO]'}")
print("=" * 60)
