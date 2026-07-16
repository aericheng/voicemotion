/*
 * swd_slave.ino — Arduino Uno as a dumb SWD bit-bang slave.
 *
 * Host (PC Python) sends commands over UART; this sketch executes the
 * corresponding SWD line operation and responds with 4 bytes of data
 * (for reads) or a 1-byte ACK (for writes). All ADI v5 DAP logic,
 * flash programming, and Intel HEX parsing live on the host side.
 *
 * Target: ATmega328P @ 16 MHz (Arduino Uno / Nano). Uses direct PORTB
 * manipulation for maximum speed (~500 kHz effective SWCLK).
 *
 * WIRING (Arduino Uno → KXB EVB P3):
 *   D8  (PB0) → KXB P3 silk "CLK" (SWCLK)
 *   D12 (PB4) → KXB P3 silk "IO"  (SWDIO)
 *   GND       → KXB P3 silk "GND"
 *   NC        → KXB P3 silk "VDD" (leave disconnected; KXB powers
 *                its own VDD via P1 VIN or 5V)
 *
 * Pin choice rationale: D8/D12 are 3 pin-slots apart on the Arduino
 * header (~7.6 mm), so jumper wires physically cannot touch. D9/D10
 * were too close and caused apparent SWCLK↔SWDIO shorts in bring-up.
 *
 * ⚠ Voltage warning: Arduino Uno is 5V logic. PM30225V I/O pins
 *   are rated 5.8V absolute max, so direct connection works but is
 *   close to limits. For production, add 10k/20k divider on SWCLK
 *   and a 74LVC1T45 bidirectional level shifter on SWDIO. For a
 *   one-shot bring-up flash, direct 5V→3.3V is acceptable.
 *
 * UART PROTOCOL (115200 8N1, binary):
 *
 *   Host → Arduino          | Arduino → Host
 *   ------------------------|----------------------------
 *   'R'                     | 'K'                         reset (line reset + JTAG-to-SWD)
 *   'I' + n (1 byte)        | 'K'                         n SWCLK idle cycles with SWDIO low
 *   'W' + req + data[4]     | ack (1 byte: 1=OK,2=WAIT,4=FAULT,7=PROTO)
 *   'r' + req               | ack (1 byte) + data[4]      (if ack==OK)
 *
 *   `req` = 4-bit SWD request: APnDP(bit3) | RnW(bit2) | A3(bit1) | A2(bit0)
 *   Arduino computes start/parity/stop/park bits internally.
 *
 *   data is sent little-endian (bits 0-7 first).
 *
 * AUTHOR: panjit-voicemotion team
 * LICENSE: MIT (compatible with project)
 */

#include <Arduino.h>

// ---------------- Pin mapping ----------------
// Both pins on PORTB so a single register write toggles both.
// Use PB0 (D8) + PB4 (D12) — 4 bit-positions apart so dupont jumpers
// on the Arduino header physically cannot short to each other.
#define SWCLK_PIN 8  // PB0
#define SWDIO_PIN 12 // PB4

#define SWCLK_BIT (1 << 0)
#define SWDIO_BIT (1 << 4)

// ---------------- Low-level bit-bang ----------------
static inline void swclk_high() { PORTB |= SWCLK_BIT; }
static inline void swclk_low()  { PORTB &= ~SWCLK_BIT; }
static inline void swdio_high() { PORTB |= SWDIO_BIT; }
static inline void swdio_low()  { PORTB &= ~SWDIO_BIT; }
static inline void swdio_out()  { DDRB |= SWDIO_BIT; }
static inline void swdio_in()   { DDRB &= ~SWDIO_BIT; }  // high-Z; target has internal pull-up via ARM spec
static inline uint8_t swdio_read() { return (PINB & SWDIO_BIT) ? 1 : 0; }

// Half-period delay. Target SWD state machines often have a minimum
// clock frequency requirement; too slow (< 100 kHz) and the target
// may timeout internally. 2 μs half-period = 250 kHz SWCLK — a
// conservative choice that gives the SWDIO edge plenty of settling
// time over long unshielded dupont wires (signal-integrity margin).
// If you need speed, drop back to asm nops: 4 NOPs ≈ 1 MHz SWCLK.
static inline void clk_delay() {
    delayMicroseconds(2);  // 2 us half-period = 250 kHz — safe over long dupont
}

// Flip to 1 if you want to experiment with inverted SWCLK polarity
// (idle HIGH, target samples on falling edge). PM30225V did not wake
// up with this variant either, so left at 0 = standard ARM ADI v5.
#define SWCLK_IDLE_HIGH 0

static inline void write_bit(uint8_t b) {
    if (b) swdio_high(); else swdio_low();
    clk_delay();
#if SWCLK_IDLE_HIGH
    swclk_low();   // falling — target samples
    clk_delay();
    swclk_high();  // back to idle
#else
    swclk_high();  // rising — target samples
    clk_delay();
    swclk_low();
#endif
}

static inline uint8_t read_bit() {
    clk_delay();
#if SWCLK_IDLE_HIGH
    swclk_low();
    clk_delay();
    uint8_t b = swdio_read();
    swclk_high();
#else
    swclk_high();
    clk_delay();
    uint8_t b = swdio_read();
    swclk_low();
#endif
    return b;
}

static inline void turnaround() {
    clk_delay();
#if SWCLK_IDLE_HIGH
    swclk_low();
    clk_delay();
    swclk_high();
#else
    swclk_high();
    clk_delay();
    swclk_low();
#endif
}

// Clock n bits out on SWDIO, LSB-first.
static void write_bits(uint32_t data, uint8_t n) {
    swdio_out();
    for (uint8_t i = 0; i < n; i++) {
        write_bit((data >> i) & 1);
    }
}

// Read n bits from SWDIO, LSB-first.
static uint32_t read_bits(uint8_t n) {
    swdio_in();
    uint32_t data = 0;
    for (uint8_t i = 0; i < n; i++) {
        data |= ((uint32_t)read_bit()) << i;
    }
    return data;
}

// ---------------- SWD high-level primitives ----------------

// Line reset: 50+ clocks with SWDIO high. Aggressive 120 cycles
// for chips with flaky state-machine init (PM30225V / HK32 clone).
static void swd_line_reset() {
    swdio_out();
    swdio_high();
    // 60 cycles is well above the 50-cycle ARM spec minimum. We tried
    // up to 255 + 100 ms settling on PM30225V with no change in
    // behaviour — target simply does not respond to Arduino bit-bang.
    for (uint8_t i = 0; i < 60; i++) {
        clk_delay();
#if SWCLK_IDLE_HIGH
        swclk_low();
        clk_delay();
        swclk_high();
#else
        swclk_high();
        clk_delay();
        swclk_low();
#endif
    }
}

// JTAG-to-SWD switching sequence per ADI v5:
// 16-bit value 0xE79E transmitted MSB-first on SWDIO == 0x79E7 when
// shifted out LSB-first from a uint16. The wire sequence is:
// 1,1,1,0,0,1,1,1,1,0,0,1,1,1,1,0
static void swd_jtag_to_swd() {
    swdio_out();
    const uint16_t seq = 0x79E7;
    for (uint8_t i = 0; i < 16; i++) {
        write_bit((seq >> i) & 1);
    }
}

// Full "connect" sequence per ADI v5 appendix B.4:
//   1. >=50 SWCLK cycles with SWDIO=1            (exits dormant / line reset)
//   2. 16-bit JTAG-to-SWD select 0x79E7 (LSB)    (may be no-op on SWD-only MCUs)
//   3. >=50 SWCLK cycles with SWDIO=1            (line reset)
//   4. >=2 SWCLK cycles with SWDIO=0             (idle)
//   5. First DP read MUST be IDCODE (already enforced by host).
//
// Some vendor Cortex-M0 clones use only a subset of ADI v5. If the
// JTAG-to-SWD sequence desynchronises them, the simpler "line reset
// only" sequence recovers. The 'R' command does full sequence; 'L'
// does line reset only (debug alternative).
static void swd_reset() {
    swd_line_reset();
    swd_jtag_to_swd();
    swd_line_reset();
    swdio_out();
    swdio_low();
    for (uint8_t i = 0; i < 30; i++) {
        clk_delay();
#if SWCLK_IDLE_HIGH
        swclk_low();
        clk_delay();
        swclk_high();
#else
        swclk_high();
        clk_delay();
        swclk_low();
#endif
    }
}

static void swd_reset_simple() {
    swd_line_reset();
    swdio_out();
    swdio_low();
    for (uint8_t i = 0; i < 30; i++) {
        clk_delay();
#if SWCLK_IDLE_HIGH
        swclk_low();
        clk_delay();
        swclk_high();
#else
        swclk_high();
        clk_delay();
        swclk_low();
#endif
    }
}

// Compute even parity of a 32-bit word.
static uint8_t parity32(uint32_t x) {
    x ^= x >> 16;
    x ^= x >> 8;
    x ^= x >> 4;
    x ^= x >> 2;
    x ^= x >> 1;
    return x & 1;
}

// Build the 8-bit header.
// req = APnDP(3) | RnW(2) | A3(1) | A2(0)
// header = 1 | APnDP | RnW | A2 | A3 | parity | 0 | 1
// Note: A2 comes before A3 in wire order.
static uint8_t build_header(uint8_t req) {
    uint8_t apndp = (req >> 3) & 1;
    uint8_t rnw   = (req >> 2) & 1;
    uint8_t a3    = (req >> 1) & 1;
    uint8_t a2    = (req >> 0) & 1;
    uint8_t par = apndp ^ rnw ^ a2 ^ a3;
    // Bit layout LSB first: [START=1][APnDP][RnW][A2][A3][PARITY][STOP=0][PARK=1]
    return  (1 << 0)
          | (apndp << 1)
          | (rnw   << 2)
          | (a2    << 3)
          | (a3    << 4)
          | (par   << 5)
          | (0     << 6)
          | (1     << 7);
}

// Perform one SWD transaction. Returns ACK (1=OK,2=WAIT,4=FAULT,7=NoReply).
// For writes, *data_in_out is input (data to write).
// For reads,  *data_in_out is output (data received).
static uint8_t swd_transact(uint8_t req, uint32_t *data_in_out) {
    uint8_t rnw = (req >> 2) & 1;
    uint8_t header = build_header(req);

    // --- Phase 1: host sends header (8 bits) ---
    write_bits(header, 8);

    // --- Phase 2: turnaround + ACK (host reads 3 bits) ---
    swdio_in();
    turnaround();
    uint8_t ack = read_bits(3) & 0x7;

    // Accept BOTH ACK conventions: 0x1 (ARM ADI v5) and 0x4 (PM10225
    // user manual §22.4.2 table 22-3 inverted). If the target is HK32-
    // derived and uses the inverted encoding, we still want to decode
    // the data phase correctly.
    if (ack == 0x1 || ack == 0x4 /* OK */) {
        if (rnw) {
            // Read: 32 data bits + 1 parity bit, then turnaround.
            uint32_t data = read_bits(32);
            uint8_t par_rx = read_bits(1);
            (void)par_rx;  // host may verify parity
            turnaround();
            *data_in_out = data;
        } else {
            // Write: turnaround, then send 32 data + 1 parity.
            turnaround();
            swdio_out();
            write_bits(*data_in_out, 32);
            write_bit(parity32(*data_in_out));
        }
    } else {
        // WAIT / FAULT / NoReply: no data phase, just turnaround back.
        turnaround();
    }

    // Return SWDIO to low idle.
    swdio_out();
    swdio_low();
    return ack;
}

// ---------------- UART command loop ----------------

static uint8_t read_byte_blocking() {
    while (!Serial.available()) { /* spin */ }
    return Serial.read();
}

static uint32_t read_u32_blocking() {
    uint32_t v = 0;
    for (uint8_t i = 0; i < 4; i++) {
        v |= ((uint32_t)read_byte_blocking()) << (i * 8);
    }
    return v;
}

static void write_u32(uint32_t v) {
    for (uint8_t i = 0; i < 4; i++) {
        Serial.write((uint8_t)(v >> (i * 8)));
    }
}

void setup() {
    // Pin init: SWCLK as output low, SWDIO as output high (idle).
    DDRB  |= SWCLK_BIT | SWDIO_BIT;
    PORTB &= ~SWCLK_BIT;
    PORTB |= SWDIO_BIT;

    Serial.begin(115200);
    // Banner (host discards first line before entering binary mode)
    Serial.println(F("swd_slave v1 ready"));
}

void loop() {
    if (!Serial.available()) return;
    uint8_t cmd = Serial.read();

    switch (cmd) {
        case 'R': {  // Full SWD reset/connect (line-reset + JTAG→SWD + line-reset).
            swd_reset();
            Serial.write('K');
            break;
        }
        case 'L': {  // Simple reset: line-reset only, no JTAG→SWD.
            swd_reset_simple();
            Serial.write('K');
            break;
        }
        case 'X': {  // Extra-long line reset (200 cycles) + JTAG→SWD + 200 cycles.
            // For targets with unusual SWD synchronisation requirements.
            swdio_out(); swdio_high();
            for (uint16_t i = 0; i < 200; i++) {
                clk_delay(); swclk_high(); clk_delay(); swclk_low();
            }
            swd_jtag_to_swd();
            swdio_high();
            for (uint16_t i = 0; i < 200; i++) {
                clk_delay(); swclk_high(); clk_delay(); swclk_low();
            }
            swdio_low();
            for (uint8_t i = 0; i < 16; i++) {
                clk_delay(); swclk_high(); clk_delay(); swclk_low();
            }
            Serial.write('K');
            break;
        }
        case 'I': {  // N idle clocks.
            uint8_t n = read_byte_blocking();
            swdio_out();
            swdio_low();
            for (uint8_t i = 0; i < n; i++) {
                clk_delay();
                swclk_high();
                clk_delay();
                swclk_low();
            }
            Serial.write('K');
            break;
        }
        case 'W': {  // Write transaction: W + req + data[4]
            uint8_t req = read_byte_blocking() & 0x0F;  // 4-bit
            uint32_t data = read_u32_blocking();
            uint8_t ack = swd_transact(req, &data);
            Serial.write(ack);
            break;
        }
        case 'r': {  // Read transaction: r + req → ack + data[4] if OK
            // Host is responsible for setting RnW=1 (bit 2). No forcing here.
            uint8_t req = read_byte_blocking() & 0x0F;
            uint32_t data = 0;
            uint8_t ack = swd_transact(req, &data);
            Serial.write(ack);
            if (ack == 0x1) {
                write_u32(data);
            } else {
                write_u32(0);  // still 4 bytes so host framing is consistent
            }
            break;
        }
        case '?': {  // Ping.
            Serial.write('K');
            break;
        }
        case 'd': {  // Diagnostic: read raw SWDIO pin state (as input).
            swdio_in();
            delayMicroseconds(100);
            uint8_t s = swdio_read();
            Serial.write(s ? '1' : '0');
            break;
        }
        case 'c': {  // Check if SWCLK (D8) and SWDIO (D12) are shorted.
            // Drive SWCLK LOW, release SWDIO, read SWDIO.
            // If shorted: SWDIO reads LOW (SWCLK forces it low).
            // If separate and SWDIO has target pull-up: SWDIO reads HIGH.
            DDRB |= SWCLK_BIT;     // SWCLK output
            PORTB &= ~SWCLK_BIT;   // SWCLK = 0
            swdio_in();             // SWDIO input
            delayMicroseconds(500);
            uint8_t s = swdio_read();
            Serial.write(s ? 'S' : 'X');  // S=separate (HIGH), X=shorted/no pull-up (LOW)
            break;
        }
        case 'p': {  // Explicit pull-up test: tri-state SWCLK, test SWDIO pull states.
            // Ensure nothing is driving from our side.
            DDRB &= ~SWCLK_BIT;            // SWCLK input
            PORTB &= ~SWCLK_BIT;            // no internal pull-up on SWCLK
            DDRB &= ~SWDIO_BIT;            // SWDIO input
            // 1. With Arduino internal pull-up ENABLED on SWDIO
            PORTB |= SWDIO_BIT;
            delay(5);
            uint8_t with_pu = (PINB & SWDIO_BIT) ? 1 : 0;
            // 2. With Arduino internal pull-up DISABLED
            PORTB &= ~SWDIO_BIT;
            delay(5);
            uint8_t no_pu = (PINB & SWDIO_BIT) ? 1 : 0;
            // Send 2 bytes: [with_pu, no_pu]
            Serial.write(with_pu ? '1' : '0');
            Serial.write(no_pu ? '1' : '0');
            break;
        }
        case 'l': {  // Drive SWDIO/SWCLK LOW and hold 1s (for multimeter).
            swdio_out(); swdio_low(); swclk_low();
            delay(1000);
            Serial.write('K');
            break;
        }
        case 'h': {  // Drive SWDIO/SWCLK HIGH and hold 1s.
            swdio_out(); swdio_high(); swclk_high();
            delay(1000);
            swclk_low();
            Serial.write('K');
            break;
        }
        case 'T': {  // Toggle SWCLK 1000 times so scope/LED can catch it.
            DDRB |= SWCLK_BIT;
            for (uint16_t i = 0; i < 1000; i++) {
                PORTB |=  SWCLK_BIT;
                delayMicroseconds(10);
                PORTB &= ~SWCLK_BIT;
                delayMicroseconds(10);
            }
            Serial.write('K');
            break;
        }
        case 'x': {  // Raw read: return 4 bytes (32 clocks, SWDIO as input).
            //   Useful for capturing the first few bits after reset
            //   to see if target is responding at all.
            swdio_in();
            uint32_t v = 0;
            for (uint8_t i = 0; i < 32; i++) {
                v |= ((uint32_t)read_bit()) << i;
            }
            write_u32(v);
            break;
        }
        case 'z': {  // Full trace: req + send header + capture ACK + 33 bits.
            // Returns: hdr(1) + ack(1) + data(4) + parity(1) = 7 bytes.
            // Always reads data phase regardless of ACK, so host can
            // inspect whether target is driving anything at all.
            uint8_t req = read_byte_blocking() & 0x0F;
            uint8_t hdr = build_header(req);

            swdio_out();
            write_bits(hdr, 8);

            swdio_in();
            turnaround();
            uint8_t ack = read_bits(3) & 0x7;
            turnaround();  // for both read and write, just to make cycle budget predictable
            uint32_t data = read_bits(32);
            uint8_t par = read_bit() & 1;
            turnaround();

            swdio_out();
            swdio_low();

            Serial.write(hdr);
            Serial.write(ack);
            write_u32(data);
            Serial.write(par);
            break;
        }
        default:
            // Unknown command: consume nothing, send error byte.
            Serial.write('E');
            break;
    }
}
