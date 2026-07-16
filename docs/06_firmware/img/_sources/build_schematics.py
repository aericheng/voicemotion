#!/usr/bin/env python3
"""Generate circuit schematics (PNG) for the ORCA system wiring design doc.

Output:  docs/06_firmware/img/{power_distribution,wm8978_wiring,fsr_divider,molex_ffc_pinout}.png
"""
from pathlib import Path
import schemdraw
import schemdraw.elements as elm

OUT = Path(__file__).resolve().parent.parent
OUT.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# 1. Power distribution: 12V 5A PSU -> 5-way bus -> 5× KXB + 1× EVB
# ---------------------------------------------------------------------------
def power_distribution():
    with schemdraw.Drawing(file=str(OUT / "power_distribution.png"),
                           show=False, dpi=180) as d:
        d.config(unit=2.2, fontsize=11)

        # Input: AC 110V -> PSU
        d.add(elm.SourceV().up().label("AC 110V\nwall", loc="left"))
        d.add(elm.Line().right(d.unit))
        psu = d.add(elm.Rect(w=2.2, h=1.4).label("12V 5A\nDC PSU\nNT$300-500"))
        d.add(elm.Line().right(d.unit).at(psu.E))
        d.add(elm.Label().label("DC 12V\n(barrel 2.1/5.5)"))

        # Bus node
        d.add(elm.Line().right(d.unit))
        bus = d.add(elm.Dot(radius=0.15).label("12V bus", loc="top"))

        # Fanout: 5× KXB + 1× EVB
        labels = ["KXB #1\nP1 VIN\n(5-24V)", "KXB #2", "KXB #3",
                  "KXB #4", "KXB #5", "PM32F407 EVB\nJACK1\n(6-12V DC)"]

        for i, lbl in enumerate(labels):
            d.push()
            # stagger vertically
            y_off = (2 - i) * 1.5
            d.add(elm.Line().right(0.5).at(bus.center))
            d.add(elm.Line().down(y_off) if y_off > 0
                  else (elm.Line().up(-y_off) if y_off < 0
                        else elm.Line().right(0.01)))
            d.add(elm.Line().right(d.unit * 0.9))
            d.add(elm.Resistor().label("fuse\n(optional)", fontsize=8))
            d.add(elm.Line().right(d.unit * 0.5))
            d.add(elm.Rect(w=1.6, h=1).label(lbl, fontsize=9))
            d.pop()

        # Ground bus (annotate conceptually)
        d.add(elm.Line().down(d.unit).at(bus.center))
        d.add(elm.Ground())
        d.add(elm.Label().label("GND bus (shared)", loc="bottom"))


# ---------------------------------------------------------------------------
# 2. WM8978 I²S + I²C wiring to PM32F407
# ---------------------------------------------------------------------------
def wm8978_wiring():
    with schemdraw.Drawing(file=str(OUT / "wm8978_wiring.png"),
                           show=False, dpi=180) as d:
        d.config(unit=2.6, fontsize=11)

        # MCU side
        mcu = d.add(elm.Rect(w=3, h=6).label("PM32F407\nMCU\n(板上)"))

        # Jump pads (J88, J93, J90, J94) shown as resistor-like blocks
        signals = [
            ("PB12", "J88", "WS  (LRCK)", 7),
            ("PB13", "J93", "CK  (BCLK)", 9),
            ("PB14", "—",   "ADCDAT (in)", 9),
            ("PB15", "J90", "SD  (DACDAT)", 10),
            ("PC6",  "J94", "MCK (12.288 MHz)", 11),
        ]

        for i, (mcu_pin, jumper, sig, wm_pin) in enumerate(signals):
            y = 2.2 - i * 0.8
            # signal line from MCU right edge
            d.push()
            d.move_from(mcu.E, dx=0, dy=y)
            # MCU pin label
            d.add(elm.Label().label(mcu_pin, loc="left", fontsize=8))
            # draw line + jumper block
            d.add(elm.Line().right(0.8))
            if jumper != "—":
                d.add(elm.Switch().label(f"[{jumper}]\nJumper", fontsize=8))
            else:
                d.add(elm.Line().right(0.6))
            d.add(elm.Line().right(0.8))
            d.add(elm.Label().label(f"{sig}\n→ WM8978 pin {wm_pin}",
                                    loc="right", fontsize=8))
            d.pop()

        # I²C line separately
        d.push()
        d.move_from(mcu.E, dx=0, dy=-2)
        d.add(elm.Label().label("PB8", loc="left", fontsize=8))
        d.add(elm.Line().right(0.8))
        d.add(elm.Resistor().label("100Ω\nR13", fontsize=7))
        d.add(elm.Line().right(0.8))
        d.add(elm.Label().label("SCL (Pin 16)\nWM8978 @ 0x1A",
                                loc="right", fontsize=8))
        d.pop()

        d.push()
        d.move_from(mcu.E, dx=0, dy=-2.8)
        d.add(elm.Label().label("PB9", loc="left", fontsize=8))
        d.add(elm.Line().right(0.8))
        d.add(elm.Resistor().label("100Ω\nR14", fontsize=7))
        d.add(elm.Line().right(0.8))
        d.add(elm.Label().label("SDA (Pin 17)", loc="right", fontsize=8))
        d.pop()

        # Title banner
        d.move_from(mcu.N, dx=3, dy=0.5)
        d.add(elm.Label().label("WM8978 I²S + I²C 線路"
                                "\n(4 顆跳線帽 J88/J93/J90/J94)",
                                fontsize=11))


# ---------------------------------------------------------------------------
# 3. FSR tactile divider (per fingertip)
# ---------------------------------------------------------------------------
def fsr_divider():
    with schemdraw.Drawing(file=str(OUT / "fsr_divider.png"),
                           show=False, dpi=180) as d:
        d.config(unit=2, fontsize=11)

        d.add(elm.SourceV().up().label("+3.3V", loc="top"))
        d.add(elm.Line().right(d.unit))
        top = d.add(elm.Dot())
        d.add(elm.Resistor().down().label("R = 10 kΩ\n1% film"))
        mid = d.add(elm.Dot().label("→ MCU ADC\n(PA4/PA5/PC4/PC5/PB1)",
                                    loc="right"))
        d.add(elm.Resistor().down().label("FSR-402\n(Interlink)\n"
                                          "0-100N\n按越重R越小"))
        bot = d.add(elm.Dot())
        d.add(elm.Ground().at(bot.start))

        # Annotate formula
        d.move_from(mid.start, dx=3.2, dy=0.5)
        d.add(elm.Label().label(
            "V_adc = 3.3 × R_fsr / (R_fsr + 10kΩ)\n"
            "按壓 → R_fsr < 1kΩ → V_adc < 0.3 V\n"
            "放開 → R_fsr → ∞ → V_adc → 3.3 V",
            fontsize=9))


# ---------------------------------------------------------------------------
# 4. Molex 52745-1297 12-pin FFC pinout (motor + encoder)
# ---------------------------------------------------------------------------
def molex_ffc_pinout():
    with schemdraw.Drawing(file=str(OUT / "molex_ffc_pinout.png"),
                           show=False, dpi=180) as d:
        d.config(unit=1.5, fontsize=10)

        pins = [
            ("1", "U",    "相電流 A (phase U)",    "#ffccbc"),
            ("2", "U",    "相電流 A (duplicate)",  "#ffccbc"),
            ("3", "V",    "相電流 B (phase V)",    "#c5e1a5"),
            ("4", "V",    "相電流 B (duplicate)",  "#c5e1a5"),
            ("5", "W",    "相電流 C (phase W)",    "#b3e5fc"),
            ("6", "W",    "相電流 C (duplicate)",  "#b3e5fc"),
            ("7", "VDD",  "+3V3 encoder 電源",     "#fff59d"),
            ("8", "GND",  "共地",                 "#cfd8dc"),
            ("9", "SCK",  "SPI clock (≤25 MHz)",  "#e1bee7"),
            ("10","MOSI", "MCU → encoder cmd",    "#e1bee7"),
            ("11","MISO", "encoder → MCU angle",  "#e1bee7"),
            ("12","CSN",  "SPI chip-select (低)",  "#e1bee7"),
        ]

        d.add(elm.Label().label(
            "MOLEX 52745-1297   |   12-pin 0.5mm pitch FFC"
            "   |   馬達端 ⇄ KXB EVB P2",
            fontsize=12))

        d.move(dx=0, dy=-1)
        start = d.here
        for i, (pn, name, desc, color) in enumerate(pins):
            y = -i * 1.0
            d.push()
            # pin number box
            d.move_from(start, dx=0, dy=y)
            d.add(elm.Rect(w=1.2, h=0.9, fill=color).label(
                f"{pn}   {name}", fontsize=10))
            d.add(elm.Line().right(1))
            d.add(elm.Label().label(desc, loc="right", fontsize=9))
            d.pop()

        # Warning box
        d.push()
        d.move_from(start, dx=5.5, dy=-6.5)
        d.add(elm.Label().label(
            "⚠ same-side vs opposite-side\n"
            "FFC 腳位有正反面之分。買錯把 UVW\n"
            "相線接到 SPI 邏輯腳 → 燒 MA600。\n"
            "收到馬達後先拍照確認兩端 Molex\n"
            "方向再下單對應 FFC。",
            fontsize=9))
        d.pop()


# ---------------------------------------------------------------------------
# 5. PWM signal routing (MCU output pins -> 5× KXB)
# ---------------------------------------------------------------------------
def pwm_routing():
    with schemdraw.Drawing(file=str(OUT / "pwm_routing.png"),
                           show=False, dpi=180) as d:
        d.config(unit=2.2, fontsize=10)

        # MCU block
        mcu = d.add(elm.Rect(w=3.5, h=7).label(
            "PM32F407\nCN2/CN3 GPIO"))

        routes = [
            ("PE9  TIM1_CH1 (AF1)", "KXB #1  P1 Pin 3", "拇指 Thumb"),
            ("PE11 TIM1_CH2 (AF1)", "KXB #2  P1 Pin 3", "食指 Index"),
            ("PE13 TIM1_CH3 (AF1)", "KXB #3  P1 Pin 3", "中指 Middle"),
            ("PE14 TIM1_CH4 (AF1)", "KXB #4  P1 Pin 3", "無名 Ring"),
            ("PA6  TIM3_CH1 (AF2)", "KXB #5  P1 Pin 3", "小指 Pinky"),
        ]

        for i, (src, dst, finger) in enumerate(routes):
            y = 2.8 - i * 1.4
            d.push()
            d.move_from(mcu.E, dx=0, dy=y)
            d.add(elm.Label().label(src, loc="left", fontsize=8))
            d.add(elm.Line().right(1.5))
            d.add(elm.Label().label("20 kHz PWM\nduty 0-100%",
                                    loc="top", fontsize=7))
            d.add(elm.Arrow().right(1.5))
            d.add(elm.Rect(w=2.2, h=0.9, fill="#e3f2fd").label(
                f"{dst}\n→ {finger}", fontsize=9))
            d.pop()

        # Ground note at bottom
        d.move_from(mcu.S, dx=3, dy=-0.5)
        d.add(elm.Label().label(
            "共地: CN2/CN3 任一 GND pin → 5 × KXB P1 Pin 2 並接",
            fontsize=9))


if __name__ == "__main__":
    print("Generating circuit schematics...")
    power_distribution(); print("  ✓ power_distribution.png")
    wm8978_wiring();      print("  ✓ wm8978_wiring.png")
    fsr_divider();        print("  ✓ fsr_divider.png")
    molex_ffc_pinout();   print("  ✓ molex_ffc_pinout.png")
    pwm_routing();        print("  ✓ pwm_routing.png")
    print(f"Output: {OUT}")
