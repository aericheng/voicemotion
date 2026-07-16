#!/usr/bin/env python3
"""
SWD AP memory read via J-Link-proxied PM32F407 GPIO bit-bang.

Builds on swd_bitbang_via_jlink.py (IDCODE verified 0x0BB11477).
Next milestone: full DP+AP access path, read PM30225V's system memory.

Target reads:
  0x1FFFF7CC — Flash size register (16-bit value = Flash size in KB)
  0x1FFFF7AC — Unique ID (96-bit, read as 3 words)
  0x08000000 — User Flash start (reset SP + reset handler)

If all succeed with plausible values → we've proven full AHB-AP path;
next step after is Flash unlock+program (same protocol, different addresses).
"""
import subprocess
import re
import sys
import os

JLINK = r"C:\Keil_v5\ARM\Segger\JLink.exe"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CMD_FILE = os.path.join(SCRIPT_DIR, "..", "logs", "jlink_swd_ap_readmem.jlink")
LOG_FILE = os.path.join(SCRIPT_DIR, "..", "logs", "jlink_swd_ap_readmem.log")

# --- PM32F407 GPIO register addresses ---
GPIOC_MODER = 0x40020800
GPIOC_IDR   = 0x40020810
GPIOC_BSRR  = 0x40020818
RCC_AHB1ENR = 0x40023830

MODER_BOTH_OUT = 0x00000011  # PC0 output (SWDIO), PC2 output (SWCLK)
MODER_PC0_IN   = 0x00000010  # PC0 input (SWDIO released)

def bsrr(swclk, swdio):
    v = 0
    v |= 0x00000001 if swdio else 0x00010000
    v |= 0x00000004 if swclk else 0x00040000
    return v

def bsrr_swclk_only(swclk):
    return 0x00000004 if swclk else 0x00040000

# --- Global command list ---
cmds = []
read_positions = []  # marker for each IDR read (absolute cmd index)

def c(s):
    cmds.append(s)

def w4(addr, val):
    c(f"w4 0x{addr:08X}, 0x{val:08X}")

def read_idr():
    cmds.append(f"mem32 0x{GPIOC_IDR:08X}, 1")
    read_positions.append(len(cmds) - 1)

def write_bit(bit_val):
    w4(GPIOC_BSRR, bsrr(0, bit_val))
    w4(GPIOC_BSRR, bsrr(1, bit_val))

def read_bit():
    w4(GPIOC_BSRR, bsrr_swclk_only(0))
    w4(GPIOC_BSRR, bsrr_swclk_only(1))
    read_idr()

def emit_clocks_high(n):
    """Send n SWCLK cycles with SWDIO=1 (line reset material)"""
    for _ in range(n):
        write_bit(1)

def emit_clocks_low(n):
    for _ in range(n):
        write_bit(0)

def emit_bits_lsb(value, nbits):
    """Transmit `nbits` of `value` LSB first."""
    for i in range(nbits):
        write_bit((value >> i) & 1)

def parity_of(value, nbits):
    p = 0
    for i in range(nbits):
        p ^= (value >> i) & 1
    return p

# --- SWD request byte builder (LSB first on wire) ---
def request_byte(ap_not_dp, read_not_write, addr_bits_23):
    """addr_bits_23 = bits [3:2] of register addr, 2 bits. Returns byte with
    bit layout: Start=1, APnDP, RnW, A[2], A[3], Parity, Stop=0, Park=1."""
    a2 = (addr_bits_23 >> 0) & 1
    a3 = (addr_bits_23 >> 1) & 1
    body = (1) | (ap_not_dp << 1) | (read_not_write << 2) | (a2 << 3) | (a3 << 4)
    p = parity_of((ap_not_dp << 0) | (read_not_write << 1) | (a2 << 2) | (a3 << 3), 4)
    return body | (p << 5) | (0 << 6) | (1 << 7)

# --- High-level SWD transactions ---
# Tracks for each transaction: (label, ack_read_idx0, data_read_idx0, is_write)
TXNS = []

def swd_write_txn(label, ap_not_dp, addr23, data32):
    """Emit SWD write transaction. Target expects TRN2 cycle, but we pre-set
    PC0 ODR to DATA[0] before MODER switch so no float/pull-up happens during TRN.
    Sequence: 8 request (host), 3 ACK (target), 1 TRN-with-DATA[0]-driven (host),
    31 more DATA bits, 1 parity."""
    req = request_byte(ap_not_dp, 0, addr23)  # RnW=0
    emit_bits_lsb(req, 8)
    # Release SWDIO (target drives ACK)
    w4(GPIOC_MODER, MODER_PC0_IN)
    ack_start = len(read_positions)
    for _ in range(3):
        read_bit()
    # Pre-set PC0 ODR to DATA[0] value via BSRR (doesn't affect PC2)
    data_bit_0 = data32 & 1
    w4(GPIOC_BSRR, 0x00000001 if data_bit_0 else 0x00010000)
    # Switch MODER back to output — PC0 immediately drives DATA[0]
    w4(GPIOC_MODER, MODER_BOTH_OUT)
    # TRN2 clock: target samples DATA[0] (was floating+pullup before; now driven)
    w4(GPIOC_BSRR, bsrr_swclk_only(0))
    w4(GPIOC_BSRR, bsrr_swclk_only(1))
    # Send remaining 31 DATA bits
    for i in range(1, 32):
        bit = (data32 >> i) & 1
        write_bit(bit)
    # Parity
    p = parity_of(data32, 32)
    write_bit(p)
    TXNS.append((label, ack_start, None, True))

def swd_read_txn(label, ap_not_dp, addr23):
    """Emit SWD read transaction. Returns (ack_idx, data_idx_start) for parsing."""
    req = request_byte(ap_not_dp, 1, addr23)  # RnW=1
    # Request byte
    emit_bits_lsb(req, 8)
    # Release SWDIO
    w4(GPIOC_MODER, MODER_PC0_IN)
    # 3 ACK reads
    ack_start = len(read_positions)
    for _ in range(3):
        read_bit()
    # 32 DATA reads
    data_start = len(read_positions)
    for _ in range(32):
        read_bit()
    # 1 parity read
    read_bit()
    # TRN cycle (1 clock) then re-claim SWDIO
    w4(GPIOC_BSRR, bsrr_swclk_only(0))
    w4(GPIOC_BSRR, bsrr_swclk_only(1))
    w4(GPIOC_MODER, MODER_BOTH_OUT)
    TXNS.append((label, ack_start, data_start, False))

def emit_idle(n=16):
    # Idle: SWDIO=0 for n cycles. DAPLink/BMP reference uses ≥8; we use 16
    # for safety on slow bit-bang (10ms/op). Ensures DP write buffer drains.
    emit_clocks_low(n)

# ================ Begin command generation ================

c("h")                            # Halt PM32F407
w4(RCC_AHB1ENR, 0xFFFFFFFF)        # Enable all AHB1 clocks
w4(GPIOC_MODER, MODER_BOTH_OUT)    # PC0/PC2 outputs
w4(GPIOC_BSRR, bsrr(0, 1))         # Idle: SWCLK=0, SWDIO=1

# SWD reset sequence
emit_clocks_high(60)               # Line reset 1
emit_bits_lsb(0xE79E, 16)          # JTAG-to-SWD switch
emit_clocks_high(60)               # Line reset 2
emit_idle(4)                       # Idle

# Transaction 1: Read DP IDCODE (A[3:2] = 00)
swd_read_txn("DP_IDCODE", ap_not_dp=0, addr23=0b00)
emit_idle()

# Transaction 2-4: Write DP ABORT THREE times to stubbornly clear residual WDATAERR.
# First 0x1E clears all sticky flags (including leftover from prior bad runs).
# Second ABORT confirms clear if first had issues. Third is belt-and-suspenders.
# 0x1E: 4 ones, parity=0 | 0x0F (shifted): 4 ones, parity=0 → MATCH either TRN2 model.
swd_write_txn("DP_ABORT_CLEAR_1", ap_not_dp=0, addr23=0b00, data32=0x0000001E)
emit_idle()
swd_write_txn("DP_ABORT_CLEAR_2", ap_not_dp=0, addr23=0b00, data32=0x0000001E)
emit_idle()
# Also try 0x08 (only WDERRCLR, parity-stable under shift: 1 one either way)
swd_write_txn("DP_ABORT_WDERRCLR", ap_not_dp=0, addr23=0b00, data32=0x00000008)
emit_idle()

# Transaction 3: Write DP SELECT to zero DPBANKSEL (ADIv5.2 requirement).
# Without this, CTRL/STAT (A[3:2]=01) may hit DLCR/TARGETID/EVENTSTAT banks -> FAULT.
# Layout: APSEL[31:24]=0, APBANKSEL[7:4]=0, DPBANKSEL[3:0]=0 → 0x00000000
swd_write_txn("DP_SELECT_ZERO", ap_not_dp=0, addr23=0b10, data32=0x00000000)
emit_idle()

# Transaction 4: Read DP CTRL/STAT first (sanity: sticky bits should be clear after ABORT)
swd_read_txn("DP_CTRL_STAT_READ_PRE", ap_not_dp=0, addr23=0b01)
emit_idle()

# Transaction 5: Write DP CTRL/STAT to power up debug
# CSYSPWRUPREQ (bit 30) + CDBGPWRUPREQ (bit 28) = 0x50000000
swd_write_txn("DP_CTRL_STAT_WRITE", ap_not_dp=0, addr23=0b01, data32=0x50000000)
emit_idle()

# Transaction 6: Read DP CTRL/STAT to verify power ack (should show PWRUPACK bits set)
swd_read_txn("DP_CTRL_STAT_READ", ap_not_dp=0, addr23=0b01)
emit_idle()

# Transaction 5: Write AP CSW for 32-bit access, no auto-inc, priv bit
# CSW layout (per ADIv5):
#   bits [2:0] Size = 010 (word 32-bit)
#   bits [5:4] AddrInc = 00 (off), could use 01 (single) for auto-inc
#   bit  [25]  HPROT=1 (priv access) — SIZE 0x02, HPROT bits auto in some
# Common safe value: 0x23000052 — but simpler: 0x00000002 (word access, no inc)
# Let's use 0x00000002
swd_write_txn("AP_CSW_WRITE", ap_not_dp=1, addr23=0b00, data32=0x00000002)
emit_idle(8)

# Transaction 6: Write AP TAR to Flash size register address 0x1FFFF7CC
swd_write_txn("AP_TAR_FSIZE", ap_not_dp=1, addr23=0b01, data32=0x1FFFF7CC)
emit_idle(8)

# Transaction 7: Read AP DRW (first read is POSTED → returns stale value)
swd_read_txn("AP_DRW_POSTED_1", ap_not_dp=1, addr23=0b11)
emit_idle(8)

# Transaction 8: Read DP RDBUFF → returns actual value at 0x1FFFF7CC
swd_read_txn("DP_RDBUFF_FSIZE", ap_not_dp=0, addr23=0b11)
emit_idle(8)

# Transaction 9: Write AP TAR to Unique ID @ 0x1FFFF7AC
swd_write_txn("AP_TAR_UID0", ap_not_dp=1, addr23=0b01, data32=0x1FFFF7AC)
emit_idle(8)

# Transaction 10: Read AP DRW (posted)
swd_read_txn("AP_DRW_POSTED_2", ap_not_dp=1, addr23=0b11)
emit_idle(8)

# Transaction 11: Read DP RDBUFF → UID word 0
swd_read_txn("DP_RDBUFF_UID0", ap_not_dp=0, addr23=0b11)
emit_idle(8)

# Transaction 12: Write AP TAR to 0x08000000 (Flash start)
swd_write_txn("AP_TAR_FLASH0", ap_not_dp=1, addr23=0b01, data32=0x08000000)
emit_idle(8)

# Transaction 13: Read AP DRW (posted)
swd_read_txn("AP_DRW_POSTED_3", ap_not_dp=1, addr23=0b11)
emit_idle(8)

# Transaction 14: Read DP RDBUFF → Flash word 0 (should be reset SP, ~0x20000XXX)
swd_read_txn("DP_RDBUFF_FLASH0", ap_not_dp=0, addr23=0b11)
emit_idle(8)

# Final: idle bits
emit_idle(16)
c("q")

# --- Write command file ---
os.makedirs(os.path.dirname(CMD_FILE), exist_ok=True)
with open(CMD_FILE, "w") as f:
    f.write("\n".join(cmds) + "\n")

print(f"[*] Generated {len(cmds)} J-Link commands "
      f"({len(TXNS)} SWD transactions, {len(read_positions)} IDR reads) -> {CMD_FILE}",
      flush=True)
print(f"[*] Running J-Link... (estimated {len(cmds)*0.01:.0f} s)", flush=True)

# --- Run ---
result = subprocess.run(
    [JLINK, "-device", "STM32F407ZG", "-if", "SWD", "-speed", "1000",
     "-autoconnect", "1", "-CommandFile", CMD_FILE],
    capture_output=True, text=True, timeout=600
)

with open(LOG_FILE, "w") as f:
    f.write(result.stdout)

print(f"[*] J-Link log -> {LOG_FILE}", flush=True)

# --- Parse IDR readings (each is `40020810 = xxxxxxxx`) ---
idr_values = []
for line in result.stdout.splitlines():
    m = re.search(r"40020810\s*=\s*([0-9A-Fa-f]+)", line)
    if m:
        idr_values.append(int(m.group(1), 16))

print(f"[*] Captured {len(idr_values)} IDR reads (expected {len(read_positions)})", flush=True)

if len(idr_values) < len(read_positions):
    print("[!] Not enough reads captured. Tail of log:")
    for line in result.stdout.splitlines()[-20:]:
        print(f"    {line}")
    sys.exit(1)

# --- Decode each transaction ---
def parse_txn(label, ack_start, data_start, is_write):
    ack_bits = [idr_values[ack_start + i] & 1 for i in range(3)]
    ack = ack_bits[0] | (ack_bits[1] << 1) | (ack_bits[2] << 2)
    if is_write or data_start is None:
        return (label, ack, None)
    data_bits = [idr_values[data_start + i] & 1 for i in range(32)]
    data = sum(data_bits[i] << i for i in range(32))
    return (label, ack, data)

print()
print("=" * 66)
print(f"{'Transaction':26s} {'ACK':4s} {'Data':12s} {'Notes'}")
print("-" * 66)
for (label, a_start, d_start, is_w) in TXNS:
    label2, ack, data = parse_txn(label, a_start, d_start, is_w)
    ack_str = {1: "OK", 2: "WAIT", 4: "FAULT"}.get(ack, f"0x{ack:X}?")
    data_str = f"0x{data:08X}" if data is not None else "(write)"
    print(f"{label2:26s} {ack_str:4s} {data_str:12s}")

# --- Interpret results ---
print()
print("=" * 66)
print("  Interpretation:")
# Find specific transactions
def get(label):
    for t in TXNS:
        if t[0] == label:
            r = parse_txn(*t)
            return r
    return None

r_idcode = get("DP_IDCODE")
r_ctrlstat = get("DP_CTRL_STAT_READ")
r_fsize = get("DP_RDBUFF_FSIZE")
r_uid = get("DP_RDBUFF_UID0")
r_flash0 = get("DP_RDBUFF_FLASH0")

if r_idcode:
    _, _, d = r_idcode
    print(f"  DP IDCODE              = 0x{d:08X} {'(OK)' if d == 0x0BB11477 else '(UNEXPECTED)'}")

if r_ctrlstat:
    _, _, d = r_ctrlstat
    csyspwrupack = (d >> 31) & 1
    cdbgpwrupack = (d >> 29) & 1
    print(f"  DP CTRL/STAT           = 0x{d:08X}   "
          f"CSYSPWRUPACK={csyspwrupack} CDBGPWRUPACK={cdbgpwrupack}")

if r_fsize:
    _, _, d = r_fsize
    fsize_kb = d & 0xFFFF
    print(f"  Flash size @1FFFF7CC   = 0x{d:08X} -> {fsize_kb} KB "
          f"{'(expected ~32)' if 16 <= fsize_kb <= 256 else '(UNEXPECTED)'}")

if r_uid:
    _, _, d = r_uid
    print(f"  Unique ID word 0       = 0x{d:08X}  "
          f"{'(non-zero, chip alive)' if d != 0 and d != 0xFFFFFFFF else '(suspicious)'}")

if r_flash0:
    _, _, d = r_flash0
    is_sram_addr = (d & 0xFFFF0000) == 0x20000000
    print(f"  Flash[0] (reset SP)    = 0x{d:08X}  "
          f"{'(points to SRAM, looks like vendor firmware loaded)' if is_sram_addr else '(blank or unusual)'}")

print("=" * 66)
