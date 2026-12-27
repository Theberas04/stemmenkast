#!/usr/bin/env python3
"""Maakt de app-iconen (PNG) uit hetzelfde ontwerp als favicon.svg."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

PUBLIC = Path(__file__).resolve().parent.parent / "public"
BG = (14, 17, 22, 255)
RAND = (37, 44, 55, 255)
ACCENT = (78, 161, 255, 255)
BAREN = [(0.219, 0.42, 0.58), (0.359, 0.28, 0.72), (0.500, 0.17, 0.83),
         (0.641, 0.33, 0.67), (0.781, 0.44, 0.56)]


def maak(maat: int, rand: float = 0.219) -> Image.Image:
    ss = 4
    n = maat * ss
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    straal = int(n * (14 / 64))
    d.rounded_rectangle([0, 0, n - 1, n - 1], radius=straal, fill=BG,
                        outline=RAND, width=max(1, int(n * 0.031)))
    dikte = max(2, int(n * 0.078))
    for cx, top, bot in BAREN:
        x = cx * n
        y1, y2 = top * n, bot * n
        d.line([(x, y1), (x, y2)], fill=ACCENT, width=dikte)
        # ronde uiteinden
        r = dikte / 2
        d.ellipse([x - r, y1 - r, x + r, y1 + r], fill=ACCENT)
        d.ellipse([x - r, y2 - r, x + r, y2 + r], fill=ACCENT)
    return img.resize((maat, maat), Image.LANCZOS)


def main() -> int:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for naam, maat in (("icon-192.png", 192), ("icon-512.png", 512),
                       ("apple-touch-icon.png", 180)):
        maak(maat).save(PUBLIC / naam)
        print("geschreven:", PUBLIC / naam)
    # maskable: kleiner kunstwerk met ruime marge
    n = 512
    img = Image.new("RGBA", (n, n), BG)
    binnen = maak(int(n * 0.62))
    img.alpha_composite(binnen, (int(n * 0.19), int(n * 0.19)))
    img.save(PUBLIC / "icon-512-maskable.png")
    print("geschreven:", PUBLIC / "icon-512-maskable.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
