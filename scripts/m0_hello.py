#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
M0 hello — assemble + flash + verify + monitor.

Bare-metal PM32F407 firmware (STM32F407 clone, PID 0x0413) that:
  - Runs at default HSI 16 MHz post-reset (no PLL setup)
  - Enables GPIOA + USART1 clocks
  - Configures PA9 as USART1_TX (AF7)
  - Sends "Hello M0\r\n" over USART1 @ 115200 8N1
  - Halts in infinite loop

Flash path: pure USB via CH340 auto-ISP (no J-Link). DTR/RTS polarity is the
ESP-style Sequence C — see docs/03_pm32f407/m4_evb_sheet12_sram_usb_jtag.md §3.3.

Requires: pip install keystone-engine pyserial
"""

import argparse
import struct
import sys
import time
from pathlib import Path

try:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
except ImportError:
    sys.exit("pip install keystone-engine")

try:
    import serial
except ImportError:
    sys.exit("pip install pyserial")


# ---------------------------------------------------------------------------
# Part 1: firmware builder
# ---------------------------------------------------------------------------

SP_INIT = 0x20020000           # end of 128 KB SRAM (F407 has 192 KB, plenty)
FLASH_BASE = 0x08000000
RESET_HANDLER = 0x08000008     # code starts right after 8-byte vector table
MSG = b"Hello M0\r\n\x00"

def build_firmware():
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)

    def asm_src(msg_addr: int) -> str:
        return f"""
        @ ---- enable GPIOA clock: RCC_AHB1ENR |= 1 ----
        movw r0, #0x3830
        movt r0, #0x4002
        ldr r1, [r0]
        orr r1, r1, #1
        str r1, [r0]

        @ ---- enable USART1 clock: RCC_APB2ENR |= (1<<4) ----
        movw r0, #0x3844
        movt r0, #0x4002
        ldr r1, [r0]
        orr r1, r1, #0x10
        str r1, [r0]

        @ ---- PA9 in alt-func mode: GPIOA_MODER[19:18] = 10 ----
        movw r0, #0x0000
        movt r0, #0x4002
        ldr r1, [r0]
        movw r2, #0xFFFF
        movt r2, #0xFFF3
        and r1, r1, r2
        movw r2, #0x0000
        movt r2, #0x0008
        orr r1, r1, r2
        str r1, [r0]

        @ ---- PA9 AF7 (USART1): GPIOA_AFRH[7:4] = 0111 ----
        movw r0, #0x0024
        movt r0, #0x4002
        ldr r1, [r0]
        movw r2, #0xFF0F
        movt r2, #0xFFFF
        and r1, r1, r2
        movs r2, #0x70
        orr r1, r1, r2
        str r1, [r0]

        @ ---- USART1_BRR = 0x8B  (115200 from HSI 16 MHz, OVER8=0) ----
        movw r0, #0x1008
        movt r0, #0x4001
        movs r1, #0x8B
        str r1, [r0]

        @ ---- USART1_CR1 = UE|TE = (1<<13)|(1<<3) = 0x2008 ----
        movw r0, #0x100C
        movt r0, #0x4001
        movw r1, #0x2008
        str r1, [r0]

        @ ---- transmit loop ----
        movw r3, #{msg_addr & 0xFFFF}     @ message pointer
        movt r3, #{(msg_addr >> 16) & 0xFFFF}
        movw r4, #0x1000                  @ USART1 base (SR)
        movt r4, #0x4001

    tx_loop:
        ldrb r5, [r3]
        cmp r5, #0
        beq tx_done
    tx_wait:
        ldr r6, [r4]                      @ USART1_SR
        tst r6, #0x80                     @ TXE
        beq tx_wait
        strb r5, [r4, #4]                 @ USART1_DR
        adds r3, r3, #1
        b tx_loop

    tx_done:
        b tx_done
        """

    # First pass with dummy addr just to measure code length
    code1, _ = ks.asm(asm_src(0xDEADBEEF), addr=RESET_HANDLER)
    code1 = bytes(code1)
    msg_addr = RESET_HANDLER + len(code1)

    # Second pass with real msg address (movw/movt encoding is constant width)
    code2, _ = ks.asm(asm_src(msg_addr), addr=RESET_HANDLER)
    code2 = bytes(code2)
    assert len(code2) == len(code1), "code size changed between passes"

    vector_table = struct.pack("<II", SP_INIT, RESET_HANDLER | 1)  # Thumb bit
    firmware = vector_table + code2 + MSG
    # Pad to multiple of 4 (stm32 write-memory needs word-aligned size)
    while len(firmware) % 4:
        firmware += b"\x00"
    return firmware, msg_addr


# ---------------------------------------------------------------------------
# Part 2: STM32 bootloader client (ESP-style DTR/RTS, Sequence C)
# ---------------------------------------------------------------------------

def enter_bootloader(ser):
    # step 1: DTR off, RTS on
    ser.setDTR(False); ser.setRTS(True);  time.sleep(0.05)
    # step 2: flip both — DTR on, RTS off (NRST edge)
    ser.setDTR(True);  ser.setRTS(False); time.sleep(0.05)
    # step 3: release NRST, keep BOOT0 latched
    ser.setDTR(True);  ser.setRTS(True);  time.sleep(0.5)
    ser.reset_input_buffer()
    ser.reset_output_buffer()

def release_to_flash(ser):
    # BOOT0 low + pulse NRST, then release
    ser.setDTR(False); ser.setRTS(True);  time.sleep(0.05)
    ser.setRTS(False)

def read_exact(ser, n, tag="read"):
    data = ser.read(n)
    if len(data) != n:
        raise RuntimeError(f"{tag}: got {len(data)}/{n} bytes: {data.hex()}")
    return data

def ack(ser, tag, timeout=2.0):
    old = ser.timeout
    ser.timeout = timeout
    try:
        b = ser.read(1)
    finally:
        ser.timeout = old
    if not b:
        raise RuntimeError(f"{tag}: timeout waiting for ACK")
    if b[0] == 0x79:
        return
    if b[0] == 0x1F:
        raise RuntimeError(f"{tag}: NACK (0x1F)")
    raise RuntimeError(f"{tag}: unexpected 0x{b[0]:02X}")

def cmd(ser, c, tag):
    ser.write(bytes([c, 0xFF ^ c]))
    ack(ser, f"{tag} cmd 0x{c:02X}")

def handshake(ser):
    ser.write(bytes([0x7F]))
    ack(ser, "handshake")

def get_id(ser):
    cmd(ser, 0x02, "get-id")
    n = ser.read(1)[0]
    pid = ser.read(n + 1)
    ack(ser, "get-id end")
    return int.from_bytes(pid, "big")

def extended_erase_all(ser):
    cmd(ser, 0x44, "ext-erase")
    # Global erase = 0xFFFF (MSB first) + checksum 0x00
    ser.write(bytes([0xFF, 0xFF, 0x00]))
    ack(ser, "ext-erase done", timeout=30.0)

def write_block(ser, addr, data):
    assert 0 < len(data) <= 256 and len(data) % 4 == 0
    cmd(ser, 0x31, "write-mem")
    addr_bytes = struct.pack(">I", addr)
    xor = 0
    for b in addr_bytes: xor ^= b
    ser.write(addr_bytes + bytes([xor]))
    ack(ser, "write addr")
    n = len(data) - 1
    xor = n
    for b in data: xor ^= b
    ser.write(bytes([n]) + data + bytes([xor]))
    ack(ser, "write data", timeout=3.0)

def read_block(ser, addr, length):
    assert 0 < length <= 256
    cmd(ser, 0x11, "read-mem")
    addr_bytes = struct.pack(">I", addr)
    xor = 0
    for b in addr_bytes: xor ^= b
    ser.write(addr_bytes + bytes([xor]))
    ack(ser, "read addr")
    n = length - 1
    ser.write(bytes([n, 0xFF ^ n]))
    ack(ser, "read count")
    return read_exact(ser, length, "read data")


# ---------------------------------------------------------------------------
# Part 3: UART monitor (after releasing to user code)
# ---------------------------------------------------------------------------

def monitor(port, duration=5.0):
    ser = serial.Serial(port, 115200, parity="N", bytesize=8, stopbits=1,
                        timeout=0.1)
    # Force-release to user flash (DTR/RTS both deasserted, pulse RTS)
    release_to_flash(ser); time.sleep(0.2)
    got = bytearray()
    t_end = time.monotonic() + duration
    while time.monotonic() < t_end:
        chunk = ser.read(256)
        if chunk: got.extend(chunk)
    ser.close()
    return bytes(got)


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------

def log(msg, file=None):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    if file: file.write(line + "\n"); file.flush()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--log", default=None)
    ap.add_argument("--out-bin", default="logs/hello_m0.bin")
    ap.add_argument("--skip-flash", action="store_true")
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8") if args.log else None
    try:
        log("=== M0 hello: build + flash + monitor ===", logf)

        # ---------- build firmware ----------
        log("[build] assembling Thumb-2 via keystone-engine", logf)
        fw, msg_addr = build_firmware()
        log(f"[build] total size: {len(fw)} bytes", logf)
        log(f"[build] vector table: SP=0x{SP_INIT:08X}, Reset=0x{RESET_HANDLER:08X}", logf)
        log(f"[build] message at: 0x{msg_addr:08X} ({MSG!r})", logf)

        Path(args.out_bin).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_bin).write_bytes(fw)
        log(f"[build] wrote {args.out_bin}", logf)

        # hex dump first 64 bytes
        hex_preview = " ".join(f"{b:02X}" for b in fw[:64])
        log(f"[build] head: {hex_preview}", logf)

        if args.skip_flash:
            log("[done] --skip-flash requested, stopping here", logf)
            return

        # ---------- enter bootloader ----------
        log(f"[flash] opening {args.port} @ 115200 8E1", logf)
        ser = serial.Serial(args.port, 115200, parity="E", bytesize=8,
                            stopbits=1, timeout=2.0)
        log("[flash] sequence C: DTR/RTS auto-ISP", logf)
        enter_bootloader(ser)
        handshake(ser)
        log("[flash] handshake 0x79 ACK received", logf)

        pid = get_id(ser)
        log(f"[flash] chip PID: 0x{pid:04X} (expected 0x0413)", logf)
        if pid != 0x0413:
            log(f"[WARN] unexpected PID, proceeding anyway", logf)

        # ---------- erase ----------
        log("[flash] extended erase (global)...", logf)
        t0 = time.monotonic()
        extended_erase_all(ser)
        log(f"[flash] erase complete in {time.monotonic() - t0:.2f}s", logf)

        # ---------- write ----------
        log(f"[flash] writing {len(fw)} bytes at 0x{FLASH_BASE:08X}...", logf)
        for off in range(0, len(fw), 256):
            chunk = fw[off:off + 256]
            write_block(ser, FLASH_BASE + off, chunk)
            log(f"[flash]   wrote 0x{FLASH_BASE + off:08X}  ({len(chunk)} B)", logf)

        # ---------- verify ----------
        log("[flash] verifying (read-back)...", logf)
        vr = bytearray()
        for off in range(0, len(fw), 256):
            got = read_block(ser, FLASH_BASE + off,
                             min(256, len(fw) - off))
            vr.extend(got)
        match = bytes(vr) == fw
        log(f"[flash] verify: {'OK - bytes match' if match else 'MISMATCH!'}", logf)
        if not match:
            for i in range(0, min(len(fw), len(vr)), 16):
                if fw[i:i+16] != vr[i:i+16]:
                    log(f"  @0x{FLASH_BASE+i:08X} fw={fw[i:i+16].hex()} read={vr[i:i+16].hex()}", logf)
            raise RuntimeError("verify failed")

        # ---------- release to user code ----------
        log("[flash] releasing BOOT0, pulsing NRST -> user flash", logf)
        release_to_flash(ser)
        ser.close()
        time.sleep(0.3)

        # ---------- monitor ----------
        log(f"[monitor] listening on {args.port} @ 115200 8N1 for 5s...", logf)
        got = monitor(args.port, duration=5.0)
        log(f"[monitor] received {len(got)} bytes", logf)
        log(f"[monitor] hex: {got.hex()}", logf)
        try:
            text = got.decode("utf-8", errors="replace")
            log(f"[monitor] text: {text!r}", logf)
        except Exception as e:
            log(f"[monitor] decode error: {e}", logf)

        if b"Hello M0" in got:
            log("*** M0 MILESTONE PASSED *** board printed 'Hello M0'", logf)
            return 0
        else:
            log("*** M0 FAIL *** expected 'Hello M0' not seen", logf)
            return 1

    finally:
        if logf: logf.close()


if __name__ == "__main__":
    sys.exit(main() or 0)
