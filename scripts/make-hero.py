#!/usr/bin/env python3
"""Bouwt docs/img/hero.png uit de schermafbeeldingen."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

IMG = Path(__file__).resolve().parent.parent / "docs" / "img"
W, H = 1600, 700
BG = (244, 247, 251)
ACCENT = (46, 163, 242)
TEKST = (15, 23, 42)
DIM = (91, 107, 128)

FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def font(maat: int) -> ImageFont.FreeTypeFont:
    for pad in FONTS:
        if Path(pad).exists():
            return ImageFont.truetype(pad, maat)
    return ImageFont.load_default()


def hoofd() -> Image.Image:
    doek = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(doek)
    d.text((64, 46), "Stemmenkast", font=font(58), fill=TEKST)
    d.text((66, 118), "Zes of twaalf instrumentstembanden uit elk nummer - en mengen in de browser",
           font=font(23), fill=DIM)
    d.rectangle([64, 176, 64 + 220, 182], fill=ACCENT)

    meng = Image.open(IMG / "03-mengpaneel.png").convert("RGB")
    toev = Image.open(IMG / "01-toevoegen.png").convert("RGB")

    doelh = 440
    schaal = doelh / meng.height
    meng = meng.resize((int(meng.width * schaal), doelh), Image.LANCZOS)
    schaal2 = doelh / toev.height
    toev = toev.resize((int(toev.width * schaal2), doelh), Image.LANCZOS)

    y = 210
    x = 64
    doek.paste(toev, (x, y))
    d.rectangle([x - 1, y - 1, x + toev.width, y + toev.height], outline=(37, 44, 55))
    x2 = x + toev.width + 36
    doek.paste(meng, (x2, y))
    d.rectangle([x2 - 1, y - 1, x2 + meng.width, y + meng.height], outline=(37, 44, 55))
    return doek


def main() -> int:
    hoofd().save(IMG / "hero.png")
    print("geschreven:", IMG / "hero.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
