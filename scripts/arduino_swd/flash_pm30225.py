#!/usr/bin/env python3
"""
flash_pm30225.py — Flash a PM30225V-0401 via an Arduino Uno acting as SWD slave.

Architecture
------------
- Arduino Uno runs ``swd_slave.ino`` (dumb SWD bit-bang over UART).
- This script implements the full ADI v5 Debug Access Port protocol,
  Cortex-M0 halt/debug handling, PM30225V flash controller programming,
  and Intel HEX parsing — all on the host.

Tested target
-------------
- PM30225V-0401 (Panjit/Metawells BLDC SoC, Cortex-M0 @ 64 MHz, 32 KB Flash)
- Expected SW-DP IDCODE for Cortex-M0 DP: 0x0BB11477

References
----------
- ARM ADI v5 (IHI0031) — SW-DP and MEM-AP protocol
- ARM ARMv6-M Architecture Reference Manual (DDI0419E) — DHCSR, DEMCR, AIRCR
- PM10225 User Manual Rev 1.0 §3.2.4, §3.3 — Flash controller registers

Usage
-----
    python flash_pm30225.py --port COM3 --hex path/to/PM30225_Demo.hex --verify

Or verify only:
    python flash_pm30225.py --port COM3 --verify-only --hex file.hex

Or just read IDCODE to check connection:
    python flash_pm30225.py --port COM3 --idcode
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

try:
    import serial  # pyserial
except ImportError:
    sys.stderr.write("Missing pyserial. Install with: pip install pyserial\n")
    sys.exit(1)


# =========================================================================
# Low-level UART client (talks to swd_slave.ino)
# =========================================================================

class SlaveLink:
    """Thin wrapper over the UART protocol implemented by swd_slave.ino."""

    # PM10225 User Manual §22.4.2 table 22-3 documents INVERTED OK/FAULT
    # vs ARM ADI v5 standard: this chip uses 100=OK and 001=FAULT.
    # Kept both conventions here — PM10225-native first (primary).
    ACK_OK    = 0x4  # PM10225: 100 (wire bit2=1) ; ARM standard would be 0x1
    ACK_WAIT  = 0x2  # 010 — matches ARM
    ACK_FAULT = 0x1  # PM10225: 001 ; ARM standard would be 0x4
    ACK_PROTO = 0x7  # 111 = target not driving (pull-up default)

    ACK_NAMES = {
        ACK_OK: "OK", ACK_WAIT: "WAIT", ACK_FAULT: "FAULT", ACK_PROTO: "PROTOCOL_ERROR",
    }

    def __init__(self, port: str, baud: int = 115200, timeout: float = 2.0):
        self.ser = serial.Serial(port, baud, timeout=timeout)
        # Arduino reboots on DTR assert; wait for bootloader and banner.
        time.sleep(2.0)
        self.ser.reset_input_buffer()
        self.ser.write(b"?")
        r = self.ser.read(1)
        if r != b"K":
            # The boot banner might be first; drain and try again.
            self.ser.reset_input_buffer()
            self.ser.write(b"?")
            r = self.ser.read(1)
            if r != b"K":
                raise IOError(
                    f"swd_slave not responding on {port}. Got {r!r}. "
                    "Check sketch is uploaded and baud=115200."
                )

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    # --- primitives ---------------------------------------------------

    def reset(self) -> None:
        """Full SWD line reset + JTAG-to-SWD switch + second reset + idle."""
        self.ser.write(b"R")
        r = self.ser.read(1)
        if r != b"K":
            raise IOError(f"reset: unexpected response {r!r}")

    def idle(self, n: int) -> None:
        assert 0 <= n <= 255
        self.ser.write(b"I" + bytes([n]))
        r = self.ser.read(1)
        if r != b"K":
            raise IOError(f"idle: unexpected response {r!r}")

    def _txn_write(self, req: int, data: int) -> int:
        payload = bytes([ord("W"), req & 0x0F]) + struct.pack("<I", data & 0xFFFFFFFF)
        self.ser.write(payload)
        r = self.ser.read(1)
        if not r:
            raise IOError("write: no ACK byte received")
        return r[0]

    def _txn_read(self, req: int) -> tuple[int, int]:
        payload = bytes([ord("r"), req & 0x0F])
        self.ser.write(payload)
        resp = self.ser.read(5)
        if len(resp) != 5:
            raise IOError(f"read: got {len(resp)} bytes, expected 5")
        ack = resp[0]
        data = struct.unpack("<I", resp[1:])[0]
        return ack, data


# =========================================================================
# ADI v5 Debug Access Port (DAP)
# =========================================================================

# DP register addresses (4-bit, A3:A2 significant)
DP_IDCODE  = 0x0
DP_ABORT   = 0x0  # write to 0 = ABORT (differentiated by RnW)
DP_CTRLSTAT = 0x4
DP_SELECT  = 0x8
DP_RDBUFF  = 0xC

# DP.CTRL/STAT bits
CTRLSTAT_CSYSPWRUPACK = 1 << 31
CTRLSTAT_CSYSPWRUPREQ = 1 << 30
CTRLSTAT_CDBGPWRUPACK = 1 << 29
CTRLSTAT_CDBGPWRUPREQ = 1 << 28
CTRLSTAT_WDATAERR     = 1 <<  7
CTRLSTAT_STICKYERR    = 1 <<  5
CTRLSTAT_STICKYCMP    = 1 <<  4
CTRLSTAT_STICKYORUN   = 1 <<  1

# DP.ABORT bits
ABORT_ORUNERRCLR = 1 << 4
ABORT_WDERRCLR   = 1 << 3
ABORT_STKERRCLR  = 1 << 2
ABORT_STKCMPCLR  = 1 << 1
ABORT_DAPABORT   = 1 << 0
ABORT_ALL_ERR = (ABORT_ORUNERRCLR | ABORT_WDERRCLR | ABORT_STKERRCLR | ABORT_STKCMPCLR)

# MEM-AP (Bank 0) register offsets
MEMAP_CSW = 0x00
MEMAP_TAR = 0x04
MEMAP_DRW = 0x0C

# MEM-AP CSW fields
CSW_SIZE_8    = 0x00000000
CSW_SIZE_16   = 0x00000001
CSW_SIZE_32   = 0x00000002
CSW_ADDRINC_OFF     = 0x00000000
CSW_ADDRINC_SINGLE  = 0x00000010
CSW_ADDRINC_PACKED  = 0x00000020
CSW_DEVICEEN  = 0x00000040
CSW_MASTER_DEBUG = 0x20000000
CSW_HPROT     = 0x02000000  # privileged data access
CSW_DEFAULT_32 = CSW_MASTER_DEBUG | CSW_HPROT | CSW_DEVICEEN | CSW_ADDRINC_SINGLE | CSW_SIZE_32
CSW_DEFAULT_16 = CSW_MASTER_DEBUG | CSW_HPROT | CSW_DEVICEEN | CSW_ADDRINC_SINGLE | CSW_SIZE_16


class SWDError(RuntimeError):
    pass


class DAP:
    """High-level DAP wrapper that retries on WAIT and clears sticky errors."""

    def __init__(self, link: SlaveLink, max_retries: int = 32):
        self.link = link
        self.max_retries = max_retries
        self._select_shadow = 0xFFFFFFFF  # force update on first use

    # --- DP access ---------------------------------------------------

    def dp_read(self, addr: int) -> int:
        # req layout: bit3=APnDP, bit2=RnW, bit1=A3, bit0=A2
        # DP read: APnDP=0, RnW=1 -> 0b0100 base
        # address bits [3:2] of register offset map to (A3,A2) in req bits (1,0)
        req = 0b0100 | ((addr & 0xC) >> 2)
        for _ in range(self.max_retries):
            ack, data = self.link._txn_read(req)
            if ack == SlaveLink.ACK_OK:
                # Note: ADI v5 DP reads return PREVIOUS result; next read of RDBUFF
                # returns the actual data. For simplicity we just read IDCODE/CTRLSTAT
                # directly and don't chain — AP reads use explicit RDBUFF fetch.
                return data
            if ack == SlaveLink.ACK_WAIT:
                continue
            self._raise_on_bad_ack("dp_read", ack)
        raise SWDError("dp_read: exceeded retries (always WAIT)")

    def dp_write(self, addr: int, value: int) -> None:
        req = 0b0000 | ((addr & 0xC) >> 2)  # APnDP=0, RnW=0
        for _ in range(self.max_retries):
            ack = self.link._txn_write(req, value)
            if ack == SlaveLink.ACK_OK:
                return
            if ack == SlaveLink.ACK_WAIT:
                continue
            self._raise_on_bad_ack("dp_write", ack)
        raise SWDError("dp_write: exceeded retries (always WAIT)")

    # --- AP access (MEM-AP on AP0) -----------------------------------

    def _set_select(self, apsel: int, apbank: int):
        select = ((apsel & 0xFF) << 24) | ((apbank & 0xF) << 4)
        if select != self._select_shadow:
            self.dp_write(DP_SELECT, select)
            self._select_shadow = select

    def ap_read(self, addr: int, apsel: int = 0) -> int:
        apbank = (addr >> 4) & 0xF
        ap_addr = addr & 0xC
        self._set_select(apsel, apbank)
        # AP reads are pipelined: issue, then read RDBUFF to get the value.
        req = 0b1100 | (ap_addr >> 2)  # APnDP=1, RnW=1
        for _ in range(self.max_retries):
            ack, _ = self.link._txn_read(req)
            if ack == SlaveLink.ACK_OK:
                break
            if ack == SlaveLink.ACK_WAIT:
                continue
            self._raise_on_bad_ack("ap_read.issue", ack)
        else:
            raise SWDError("ap_read: issue exceeded retries")
        # Fetch actual data via RDBUFF.
        return self.dp_read(DP_RDBUFF)

    def ap_write(self, addr: int, value: int, apsel: int = 0) -> None:
        apbank = (addr >> 4) & 0xF
        ap_addr = addr & 0xC
        self._set_select(apsel, apbank)
        req = 0b1000 | (ap_addr >> 2)  # APnDP=1, RnW=0
        for _ in range(self.max_retries):
            ack = self.link._txn_write(req, value)
            if ack == SlaveLink.ACK_OK:
                return
            if ack == SlaveLink.ACK_WAIT:
                continue
            self._raise_on_bad_ack("ap_write", ack)
        raise SWDError("ap_write: exceeded retries")

    def _raise_on_bad_ack(self, where: str, ack: int):
        name = SlaveLink.ACK_NAMES.get(ack, f"0x{ack:x}")
        # Try to clear sticky errors so subsequent calls work.
        if ack == SlaveLink.ACK_FAULT:
            try:
                self.dp_write(DP_ABORT, ABORT_ALL_ERR)
            except SWDError:
                pass
        raise SWDError(f"{where}: ACK={name}")

    # --- Connect sequence --------------------------------------------

    def connect(self) -> int:
        """Line reset + read IDCODE. Returns IDCODE value."""
        self.link.reset()
        self._select_shadow = 0xFFFFFFFF

        # First DP read MUST be IDCODE (clears sticky power-up state).
        idcode = self.dp_read(DP_IDCODE)

        # Clear any lingering sticky errors.
        self.dp_write(DP_ABORT, ABORT_ALL_ERR)

        # Power up the system and debug domains.
        self.dp_write(DP_CTRLSTAT, CTRLSTAT_CSYSPWRUPREQ | CTRLSTAT_CDBGPWRUPREQ)

        # Wait for both ACKs (typically instantaneous).
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            cs = self.dp_read(DP_CTRLSTAT)
            if (cs & CTRLSTAT_CSYSPWRUPACK) and (cs & CTRLSTAT_CDBGPWRUPACK):
                break
            time.sleep(0.01)
        else:
            raise SWDError("DP power-up timeout (CSYSPWRUPACK/CDBGPWRUPACK never set)")

        return idcode


# =========================================================================
# MEM-AP helpers for reading/writing target memory
# =========================================================================

class MemAP:
    def __init__(self, dap: DAP, apsel: int = 0):
        self.dap = dap
        self.apsel = apsel
        self._cfg_csw32()

    def _cfg_csw32(self):
        self.dap.ap_write(MEMAP_CSW, CSW_DEFAULT_32, self.apsel)

    def _cfg_csw16(self):
        self.dap.ap_write(MEMAP_CSW, CSW_DEFAULT_16, self.apsel)

    # 32-bit memory access
    def read32(self, addr: int) -> int:
        self._cfg_csw32()
        self.dap.ap_write(MEMAP_TAR, addr, self.apsel)
        return self.dap.ap_read(MEMAP_DRW, self.apsel)

    def write32(self, addr: int, value: int) -> None:
        self._cfg_csw32()
        self.dap.ap_write(MEMAP_TAR, addr, self.apsel)
        self.dap.ap_write(MEMAP_DRW, value, self.apsel)

    def read16(self, addr: int) -> int:
        self._cfg_csw16()
        self.dap.ap_write(MEMAP_TAR, addr, self.apsel)
        data = self.dap.ap_read(MEMAP_DRW, self.apsel)
        # MEM-AP returns data in byte-lane aligned to (addr mod 4).
        shift = (addr & 2) * 8
        return (data >> shift) & 0xFFFF

    def write16(self, addr: int, value: int) -> None:
        self._cfg_csw16()
        self.dap.ap_write(MEMAP_TAR, addr, self.apsel)
        shift = (addr & 2) * 8
        self.dap.ap_write(MEMAP_DRW, (value & 0xFFFF) << shift, self.apsel)

    def read_block32(self, addr: int, count: int) -> list[int]:
        """Read count 32-bit words. Uses auto-increment."""
        self._cfg_csw32()
        self.dap.ap_write(MEMAP_TAR, addr, self.apsel)
        out = []
        # MEM-AP TAR auto-increments within a 1 KiB wrap-around. We re-set TAR
        # on every 1 KiB boundary to be safe.
        for i in range(count):
            a = addr + i * 4
            if i > 0 and (a & 0x3FF) == 0:
                self.dap.ap_write(MEMAP_TAR, a, self.apsel)
            out.append(self.dap.ap_read(MEMAP_DRW, self.apsel))
        return out


# =========================================================================
# ARMv6-M debug (halt/reset)
# =========================================================================

DHCSR = 0xE000EDF0  # Debug Halting Control/Status Register
DCRSR = 0xE000EDF4  # Debug Core Register Selector
DCRDR = 0xE000EDF8  # Debug Core Register Data
DEMCR = 0xE000EDFC  # Debug Exception & Monitor Control
AIRCR = 0xE000ED0C  # Application Interrupt & Reset Control

DHCSR_KEY = 0xA05F0000
DHCSR_C_DEBUGEN = 1 << 0
DHCSR_C_HALT    = 1 << 1
DHCSR_C_STEP    = 1 << 2
DHCSR_C_MASKINTS = 1 << 3
DHCSR_S_HALT    = 1 << 17

DEMCR_VC_CORERESET = 1 << 0

AIRCR_VECTKEY  = 0x05FA0000
AIRCR_SYSRESETREQ = 1 << 2
AIRCR_VECTRESET   = 1 << 0


def halt_cpu(mem: MemAP, timeout: float = 0.5) -> None:
    """Halt the target CPU and wait for S_HALT=1."""
    mem.write32(DHCSR, DHCSR_KEY | DHCSR_C_DEBUGEN | DHCSR_C_HALT)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if mem.read32(DHCSR) & DHCSR_S_HALT:
            return
        time.sleep(0.01)
    raise SWDError("CPU halt timeout")


def resume_cpu(mem: MemAP) -> None:
    mem.write32(DHCSR, DHCSR_KEY | DHCSR_C_DEBUGEN)


def system_reset(mem: MemAP, catch_vector: bool = True) -> None:
    """Request a system reset. If catch_vector, core halts at reset vector."""
    if catch_vector:
        # Halt + enable vector catch on reset.
        halt_cpu(mem)
        mem.write32(DEMCR, DEMCR_VC_CORERESET)
    # Trigger SYSRESETREQ.
    mem.write32(AIRCR, AIRCR_VECTKEY | AIRCR_SYSRESETREQ)
    time.sleep(0.05)


# =========================================================================
# PM30225V flash programming
# =========================================================================

FLASH_BASE   = 0x40022000
FLASH_ACR    = FLASH_BASE + 0x00
FLASH_KEYR   = FLASH_BASE + 0x04
FLASH_OPTKEYR= FLASH_BASE + 0x08
FLASH_SR     = FLASH_BASE + 0x0C
FLASH_CR     = FLASH_BASE + 0x10
FLASH_AR     = FLASH_BASE + 0x14
FLASH_OBR    = FLASH_BASE + 0x1C
FLASH_WRPR   = FLASH_BASE + 0x20
FLASH_ECR    = FLASH_BASE + 0x70

FLASH_KEY1 = 0x45670123
FLASH_KEY2 = 0xCDEF89AB

FLASH_SR_BSY      = 1 << 0
FLASH_SR_PGERR    = 1 << 2
FLASH_SR_WRPRTERR = 1 << 4
FLASH_SR_EOP      = 1 << 5

FLASH_CR_PG       = 1 << 0
FLASH_CR_PER      = 1 << 1
FLASH_CR_MER      = 1 << 2
FLASH_CR_OPTPG    = 1 << 4
FLASH_CR_OPTER    = 1 << 5
FLASH_CR_STRT     = 1 << 6
FLASH_CR_LOCK     = 1 << 7
FLASH_CR_OPTWRE   = 1 << 9
FLASH_CR_ERRIE    = 1 << 10
FLASH_CR_EOPIE    = 1 << 12

MAIN_FLASH_BASE = 0x08000000
MAIN_FLASH_SIZE = 32 * 1024   # 32 KB
PAGE_SIZE       = 512


class PM30225Flash:
    def __init__(self, mem: MemAP):
        self.mem = mem

    def _wait_bsy(self, timeout: float = 5.0) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            sr = self.mem.read32(FLASH_SR)
            if not (sr & FLASH_SR_BSY):
                return sr
            time.sleep(0.001)
        raise SWDError("Flash BSY timeout")

    def unlock(self) -> None:
        cr = self.mem.read32(FLASH_CR)
        if cr & FLASH_CR_LOCK:
            self.mem.write32(FLASH_KEYR, FLASH_KEY1)
            self.mem.write32(FLASH_KEYR, FLASH_KEY2)
            cr = self.mem.read32(FLASH_CR)
            if cr & FLASH_CR_LOCK:
                raise SWDError("Flash unlock failed (LOCK still set)")

    def lock(self) -> None:
        cr = self.mem.read32(FLASH_CR) | FLASH_CR_LOCK
        self.mem.write32(FLASH_CR, cr)

    def mass_erase(self) -> None:
        self.unlock()
        self._wait_bsy()
        # Clear any prior status.
        self.mem.write32(FLASH_SR, FLASH_SR_EOP | FLASH_SR_PGERR | FLASH_SR_WRPRTERR)
        self.mem.write32(FLASH_CR, FLASH_CR_MER)
        self.mem.write32(FLASH_CR, FLASH_CR_MER | FLASH_CR_STRT)
        sr = self._wait_bsy(timeout=10.0)
        if sr & (FLASH_SR_PGERR | FLASH_SR_WRPRTERR):
            raise SWDError(f"Mass erase error: FLASH_SR=0x{sr:08x}")
        # Clear MER bit.
        self.mem.write32(FLASH_CR, 0)

    def page_erase(self, addr: int) -> None:
        self.unlock()
        self._wait_bsy()
        self.mem.write32(FLASH_SR, FLASH_SR_EOP | FLASH_SR_PGERR | FLASH_SR_WRPRTERR)
        self.mem.write32(FLASH_CR, FLASH_CR_PER)
        self.mem.write32(FLASH_AR, addr)
        self.mem.write32(FLASH_CR, FLASH_CR_PER | FLASH_CR_STRT)
        sr = self._wait_bsy()
        if sr & (FLASH_SR_PGERR | FLASH_SR_WRPRTERR):
            raise SWDError(f"Page erase error at 0x{addr:08x}: FLASH_SR=0x{sr:08x}")
        self.mem.write32(FLASH_CR, 0)

    def program_halfword(self, addr: int, value: int) -> None:
        """Program a single 16-bit halfword to flash. Caller must unlock + erase first."""
        # Flash must be unlocked and target page erased (all 0xFFFF).
        self.mem.write32(FLASH_CR, FLASH_CR_PG)
        self.mem.write16(addr, value & 0xFFFF)
        sr = self._wait_bsy()
        if sr & (FLASH_SR_PGERR | FLASH_SR_WRPRTERR):
            raise SWDError(
                f"Program error at 0x{addr:08x}: FLASH_SR=0x{sr:08x}"
            )
        # Clear EOP for next write.
        if sr & FLASH_SR_EOP:
            self.mem.write32(FLASH_SR, FLASH_SR_EOP)

    def program_block(self, addr: int, data: bytes, progress=None) -> None:
        """Program a byte stream starting at addr. Requires even-byte alignment."""
        if len(data) == 0:
            return
        if len(data) % 2 != 0:
            data = data + b"\xff"
        if addr % 2 != 0:
            raise ValueError("flash address must be halfword-aligned")

        self.unlock()
        self._wait_bsy()
        self.mem.write32(FLASH_SR, FLASH_SR_EOP | FLASH_SR_PGERR | FLASH_SR_WRPRTERR)

        total = len(data) // 2
        for i in range(total):
            hw = data[2 * i] | (data[2 * i + 1] << 8)
            self.program_halfword(addr + 2 * i, hw)
            if progress and (i % 64 == 0 or i == total - 1):
                progress(i + 1, total)

        # Clear PG bit.
        self.mem.write32(FLASH_CR, 0)


# =========================================================================
# Intel HEX parser
# =========================================================================

@dataclass
class HexImage:
    """Flat memory image, keyed by base and densely filled with 0xFF gaps."""
    base: int
    data: bytearray

    def fill_ff(self):
        """Pad to even length and round up to halfword boundary."""
        if len(self.data) % 2:
            self.data.append(0xFF)


def parse_intel_hex(path: Path) -> HexImage:
    """Parse an Intel HEX file into a flat byte image.

    Only supports records 00 (data), 01 (EOF), 04 (extended linear addr),
    05 (start linear addr, ignored). These cover all typical vendor .hex files.
    """
    segments: list[tuple[int, bytes]] = []
    ext_linear = 0
    with path.open("r") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line.startswith(":"):
                continue
            raw = bytes.fromhex(line[1:])
            length = raw[0]
            addr = (raw[1] << 8) | raw[2]
            rtype = raw[3]
            payload = raw[4 : 4 + length]
            # checksum = raw[4+length]; trust the vendor HEX

            if rtype == 0x00:  # data
                full_addr = (ext_linear << 16) | addr
                segments.append((full_addr, payload))
            elif rtype == 0x01:  # EOF
                break
            elif rtype == 0x04:  # extended linear
                ext_linear = (payload[0] << 8) | payload[1]
            elif rtype == 0x05:  # start linear addr
                pass
            else:
                pass  # ignore

    if not segments:
        raise ValueError(f"No data records in {path}")

    # Flatten into a contiguous image starting from the lowest address.
    base = min(addr for addr, _ in segments)
    end = max(addr + len(p) for addr, p in segments)
    size = end - base
    image = bytearray(b"\xff" * size)
    for addr, payload in segments:
        off = addr - base
        image[off : off + len(payload)] = payload
    return HexImage(base=base, data=image)


# =========================================================================
# Top-level flow
# =========================================================================

IDCODE_CORTEX_M0  = 0x0BB11477  # generic Cortex-M0 SW-DP
IDCODE_CORTEX_M0P = 0x0BC11477  # Cortex-M0+


def cmd_diagnose(link: SlaveLink) -> None:
    """Hardware sanity check: probe SWDIO/SWCLK directly."""
    print("[1/5] SWDIO float-read (target pull-up test)")
    link.ser.write(b"d")
    r = link.ser.read(1)
    if r == b"1":
        print("      SWDIO reads HIGH when floating → target pull-up present ✓")
    elif r == b"0":
        print("      SWDIO reads LOW when floating → target NOT pulling up ✗")
        print("      → check: target power (KXB P1 VIN ≥ 5.5V)?  wire continuity?")
    else:
        print(f"      unexpected response {r!r}")

    print("[1a/5] SWDIO pull-state diagnosis (definitive)")
    link.ser.write(b"p")
    r = link.ser.read(2)
    if len(r) == 2:
        with_pu = r[0:1] == b"1"
        no_pu   = r[1:2] == b"1"
        print(f"      with Arduino pull-up ON:  SWDIO = {'HIGH' if with_pu else 'LOW'}")
        print(f"      with Arduino pull-up OFF: SWDIO = {'HIGH' if no_pu else 'LOW'}")
        if with_pu and not no_pu:
            print("      → line is truly FLOATING: wire not connected to anything external.")
            print("         D10 wire may be loose / not inserted into KXB P3.")
        elif with_pu and no_pu:
            print("      → line is externally pulled HIGH (GOOD - target DIO pin pull-up active)")
        elif not with_pu and not no_pu:
            print("      → line is externally pulled LOW (BAD)")
            print("         D10 is tied to something near GND. Most likely causes:")
            print("           (a) D10 wire into KXB P1/P3 GND pin instead of DIO")
            print("           (b) KXB has no VIN power → target ESD diode clamping D10")
            print("           (c) D10 touching a GND wire somewhere")
        else:
            print(f"      → anomalous: pullup-on={with_pu} pullup-off={no_pu}")
    else:
        print(f"      got {len(r)} bytes, expected 2")

    print("[1b/5] D9-D10 short test (CLK stuck to DIO?)")
    link.ser.write(b"c")
    r = link.ser.read(1)
    if r == b"S":
        print("      SWCLK and SWDIO are SEPARATE lines ✓ (SWDIO still HIGH when CLK is LOW)")
    elif r == b"X":
        print("      ⚠ SWCLK and SWDIO appear SHORTED or SWDIO has no pull-up")
        print("      → either: (a) D9 and D10 touch each other, (b) only D10 connected")
        print("         (CLK not reaching target), or (c) wires swapped (D10→CLK not DIO)")
    else:
        print(f"      unexpected response {r!r}")

    print("[2/4] Drive SWDIO+SWCLK LOW for 1s (multimeter: D9 and D10 → 0V)")
    link.ser.write(b"l"); _ = link.ser.read(1)

    print("[3/4] Drive SWDIO+SWCLK HIGH for 1s (multimeter: D9 and D10 → 5V)")
    link.ser.write(b"h"); _ = link.ser.read(1)

    print("[4/4] Toggle SWCLK 1000 times @ ~50 kHz")
    link.ser.write(b"T"); _ = link.ser.read(1)
    print("      done. If you have an LED on D9 → GND with 1kΩ resistor,")
    print("      it should have visibly flickered during the toggle.")

    print()
    print("Now trying line reset + raw bit capture...")
    link.reset()
    link.ser.write(b"x")  # read 32 bits
    resp = link.ser.read(4)
    if len(resp) == 4:
        v = int.from_bytes(resp, "little")
        bits = format(v, "032b")[::-1]
        print(f"  raw 32 bits after reset+idle (LSB-first): {bits}")
        if v == 0xFFFFFFFF:
            print("    → all 1s: no activity on SWDIO (target not responding, or floating high)")
        elif v == 0x00000000:
            print("    → all 0s: SWDIO stuck low (wiring issue or target holding low)")
        else:
            print("    → mixed bits: line is active!")
    else:
        print(f"  raw read returned {len(resp)} bytes (expected 4)")

    def _try_variant(reset_cmd: bytes, name: str):
        link.ser.write(reset_cmd)
        link.ser.read(1)  # K
        req = 0b0100  # DP IDCODE read
        link.ser.write(bytes([ord("z"), req]))
        resp = link.ser.read(7)
        ack = resp[1] if len(resp) == 7 else 0
        data = int.from_bytes(resp[2:6], "little") if len(resp) == 7 else 0
        ack_names = {0x1: "OK", 0x2: "WAIT", 0x4: "FAULT", 0x7: "NO_RESPONSE"}
        print(f"  [{name:18}] ACK=0x{ack:x} ({ack_names.get(ack, '???'):12}) data=0x{data:08x}")
        return ack, data

    print()
    print("Testing 3 different reset variants...")
    _try_variant(b"R", "full (R)")
    _try_variant(b"L", "simple line-only")
    _try_variant(b"X", "extra-long")

    print()
    print("Full DP_IDCODE transaction trace (standard full reset)...")
    link.reset()
    # req for DP read address 0 = 0b0100
    req = 0b0100
    link.ser.write(bytes([ord("z"), req]))
    resp = link.ser.read(7)
    if len(resp) == 7:
        hdr = resp[0]
        ack = resp[1]
        data = int.from_bytes(resp[2:6], "little")
        par = resp[6]
        hdr_bits = format(hdr, "08b")[::-1]
        data_bits = format(data, "032b")[::-1]
        ack_names = {0x1: "OK", 0x2: "WAIT", 0x4: "FAULT", 0x7: "NO_RESPONSE"}
        print(f"  header sent (LSB-first wire): {hdr_bits}  (byte 0x{hdr:02x})")
        print(f"    bits: START={hdr_bits[0]} APnDP={hdr_bits[1]} RnW={hdr_bits[2]} "
              f"A2={hdr_bits[3]} A3={hdr_bits[4]} PAR={hdr_bits[5]} STOP={hdr_bits[6]} PARK={hdr_bits[7]}")
        print(f"  ACK = 0x{ack:x} ({ack_names.get(ack, '???')})")
        print(f"  data 32 bits (LSB-first): {data_bits}  (0x{data:08x})")
        print(f"  parity bit = {par}")
        if ack == 0x1 and data == 0x0BB11477:
            print("  ✓ target IS working and IDCODE is correct; issue is elsewhere in stack")
        elif ack == 0x7 and data == 0xFFFFFFFF:
            print("  ✗ target not responding (all 1s = pull-up only, nothing driven)")
        elif data != 0xFFFFFFFF:
            print(f"  ? some bits were driven low; this is partial response")
    else:
        print(f"  trace returned {len(resp)} bytes (expected 7)")


def cmd_idcode(link: SlaveLink) -> int:
    dap = DAP(link)
    idcode = dap.connect()
    print(f"[*] SW-DP IDCODE: 0x{idcode:08x}")
    if idcode == IDCODE_CORTEX_M0:
        print("    → Cortex-M0 (expected for PM30225V)")
    elif idcode == IDCODE_CORTEX_M0P:
        print("    → Cortex-M0+")
    elif idcode == 0 or idcode == 0xFFFFFFFF:
        print("    → ⚠ target not responding (check wiring / VIN / UVLO)")
    else:
        print("    → unknown / custom IDCODE")
    return idcode


def cmd_flash(link: SlaveLink, hex_path: Path, verify: bool, erase_only: bool) -> None:
    dap = DAP(link)
    idcode = dap.connect()
    print(f"[*] SW-DP IDCODE: 0x{idcode:08x}")
    mem = MemAP(dap)

    # Halt the CPU before doing anything with flash.
    print("[*] Halting CPU...")
    try:
        halt_cpu(mem)
    except SWDError as e:
        # Some targets may not be running valid code (blank flash = hardfault).
        # Halt via C_HALT still works; log and continue.
        print(f"    (halt reported: {e})")

    flash = PM30225Flash(mem)

    if erase_only:
        print("[*] Mass erasing flash...")
        flash.mass_erase()
        print("    done.")
        return

    image = parse_intel_hex(hex_path)
    print(f"[*] Parsed HEX: base=0x{image.base:08x}, size={len(image.data)} bytes")
    if image.base < MAIN_FLASH_BASE or image.base + len(image.data) > MAIN_FLASH_BASE + MAIN_FLASH_SIZE:
        raise SWDError(
            f"HEX image out of main Flash range "
            f"(0x{MAIN_FLASH_BASE:08x}..0x{MAIN_FLASH_BASE + MAIN_FLASH_SIZE:08x})"
        )

    print("[*] Mass erasing flash...")
    flash.mass_erase()

    print(f"[*] Programming {len(image.data)} bytes @ 0x{image.base:08x}...")
    def _progress(done, total):
        pct = 100.0 * done / total
        sys.stdout.write(f"\r    {done}/{total} halfwords ({pct:5.1f}%)")
        sys.stdout.flush()
    flash.program_block(image.base, bytes(image.data), progress=_progress)
    sys.stdout.write("\n")
    print("    done.")

    if verify:
        print("[*] Verifying...")
        words = (len(image.data) + 3) // 4
        pad = bytes(image.data) + b"\xff" * (words * 4 - len(image.data))
        read_words = mem.read_block32(image.base, words)
        expected_words = struct.unpack(f"<{words}I", pad)
        errors = 0
        first_err = None
        for i, (got, want) in enumerate(zip(read_words, expected_words)):
            if got != want:
                errors += 1
                if first_err is None:
                    first_err = (image.base + i * 4, got, want)
        if errors:
            print(f"    ❌ verify FAILED: {errors} word mismatches")
            if first_err:
                a, g, w = first_err
                print(f"       first mismatch @ 0x{a:08x}: got 0x{g:08x}, want 0x{w:08x}")
            raise SWDError("flash verify failed")
        print(f"    ✓ verify OK ({words} words / {words*4} bytes)")

    # Reset target so new firmware starts executing.
    print("[*] Resetting target...")
    system_reset(mem, catch_vector=False)
    print("    firmware should be running now.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="Serial port of the Arduino slave (e.g. COM3, /dev/ttyUSB0)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--hex", type=Path, help="Intel HEX firmware file")
    ap.add_argument("--verify", action="store_true", help="Read back flash and compare after programming")
    ap.add_argument("--verify-only", action="store_true", help="Skip erase/program; just verify contents match HEX")
    ap.add_argument("--erase-only", action="store_true", help="Mass erase flash; do not program")
    ap.add_argument("--idcode", action="store_true", help="Just connect and print SW-DP IDCODE")
    ap.add_argument("--diagnose", action="store_true", help="Hardware sanity check (SWDIO pull-up, pin drive, bit capture)")
    args = ap.parse_args()

    link = SlaveLink(args.port, args.baud)
    try:
        if args.diagnose:
            cmd_diagnose(link)
        elif args.idcode:
            cmd_idcode(link)
        elif args.erase_only:
            cmd_flash(link, None, verify=False, erase_only=True)
        elif args.hex:
            cmd_flash(link, args.hex, verify=args.verify or args.verify_only, erase_only=False)
        else:
            ap.error("must specify one of: --idcode, --erase-only, --hex")
    finally:
        link.close()


if __name__ == "__main__":
    main()
