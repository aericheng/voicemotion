#!/usr/bin/env python3
"""FSR voltage divider schematic — English labels, no mathtext artefacts.

matplotlib interprets `R_fsr` as a math subscript expression which
produces spurious overline glyphs on the letter before the `_`. Fix:
use proper LaTeX math with explicit braces ${R_{fsr}}$ so it renders
as real subscripts, and ASCII fallback for inline prose.
"""
from pathlib import Path
import schemdraw
import schemdraw.elements as elm
import matplotlib
matplotlib.rcParams["mathtext.default"] = "regular"   # upright subscripts

OUT = Path(__file__).resolve().parent.parent

with schemdraw.Drawing(file=str(OUT / "fsr_divider.png"),
                       show=False, dpi=180) as d:
    d.config(unit=3.0, fontsize=13)

    # +3.3V rail
    d.add(elm.Line().right(3).label("+3.3 V rail", loc="top"))
    d.add(elm.Dot())

    # Pull-up resistor (label uses math braces so subscript renders cleanly)
    d.add(elm.Resistor().down().label(
        r"$R_{\mathrm{pullup}}$" + "\n10 kΩ  1 %"))

    # ADC tap
    adc = d.add(elm.Dot())
    d.add(elm.Line().right(2).at(adc.center))
    d.add(elm.Label().label(
        "→ MCU ADC pin\n(PA4 / PA5 / PC4 / PC5 / PB1)",
        loc="right", fontsize=11))

    # FSR sensor
    d.add(elm.Resistor().down().at(adc.center).label(
        "FSR-402\nInterlink\n0-100 N force"))
    d.add(elm.Ground())

    # Explanation block — underscores wrapped in math braces
    d.move(dx=-1, dy=-3)
    d.add(elm.Label().label(
        r"$V_{\mathrm{adc}} = 3.3 \times R_{\mathrm{fsr}}\,/\,"
        r"(R_{\mathrm{fsr}} + 10\,\mathrm{k\Omega})$" + "\n"
        "\n"
        r"Press   : $R_{\mathrm{fsr}} < 1\,\mathrm{k\Omega}$   "
        r"→  $V_{\mathrm{adc}} < 0.3\,\mathrm{V}$" + "\n"
        r"Release : $R_{\mathrm{fsr}} \to \infty$   "
        r"→  $V_{\mathrm{adc}} \to 3.3\,\mathrm{V}$" + "\n"
        "\n"
        "5 FSR per hand → 5 ADC channels",
        fontsize=11))

print(f"wrote {OUT / 'fsr_divider.png'}")
