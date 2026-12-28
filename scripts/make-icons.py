#!/usr/bin/env python3
"""Maakt de app-iconen (PNG) in de huisstijl van Werdens Media.

Het logo staat op een witte kaart met zachte rand, passend bij het lichte thema.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

BASIS = Path(__file__).resolve().parent.parent
PUBLIC = BASIS / "public"
LOGO = PUBLIC / "assets" / "werdens-media-logo.png"
WIT = (255, 255, 255, 255)
RAND = (227, 234, 244, 255)


def maak(maat: int, logo_deel: float = 0.68) -> Image.Image:
    ss = 4
    n = maat * ss
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, n - 1, n - 1], radius=int(n * 0.22), fill=WIT,
                        outline=RAND, width=max(1, int(n * 0.012)))
    logo = Image.open(LOGO).convert("RGBA")
    breedte = int(n * logo_deel)
    hoogte = int(logo.height * breedte / logo.width)
    logo = logo.resize((breedte, hoogte), Image.LANCZOS)
    img.alpha_composite(logo, ((n - breedte) // 2, (n - hoogte) // 2))
    return img.resize((maat, maat), Image.LANCZOS)


def main() -> int:
    if not LOGO.exists():
        print(f"Logo ontbreekt: {LOGO}", file=sys.stderr)
        return 1
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for naam, maat in (("favicon.png", 64), ("icon-192.png", 192), ("icon-512.png", 512),
                       ("apple-touch-icon.png", 180)):
        maak(maat).save(PUBLIC / naam)
        print("geschreven:", PUBLIC / naam)
    # maskable: logo kleiner, ruime marge (het systeem mag bijsnijden)
    maak(512, logo_deel=0.5).save(PUBLIC / "icon-512-maskable.png")
    print("geschreven:", PUBLIC / "icon-512-maskable.png")
    # .ico voor de Windows-app: dezelfde kaart, in alle maten die Windows vraagt
    maten = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    maak(256).save(PUBLIC / "favicon.ico", sizes=maten)
    print("geschreven:", PUBLIC / "favicon.ico")
    return 0


if __name__ == "__main__":
    sys.exit(main())
