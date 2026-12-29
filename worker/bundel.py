#!/usr/bin/env python3
"""Bouwt een bundel van de stembanden van één nummer.

Twee vormen, beide met elke stemband op een eigen kanaal/track:

* ``meerkanaals`` -- één WAV met evenveel kanalen als stembanden (16-bits PCM,
  net als de stembanden zelf). Dit is wat een DAW als Audacity, Reaper of Logic
  binnenhaalt en direct als aparte sporen neerzet. De kanaalvolgorde is de
  vaste volgorde uit ``engines.VOLGORDE``.
* ``tracks`` -- een Matroska-bestand (``.mka``) met één benoemde audiotrack per
  stemband. Dat speelt in VLC, mpv en de meeste spelers, en daar kies je per
  track welke je hoort. De FLAC-stromen worden gekopieerd, niet opnieuw
  gecodeerd: zelfde bytes, en het scheelt het meeste werk.

Gebruik:
    python worker/bundel.py --jobmap <map> --modus meerkanaals --uit <bestand>
    python worker/bundel.py --jobmap <map> --modus tracks      --uit <bestand>
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engines  # noqa: E402
import paden  # noqa: E402

# Hoeveel stembanden we tegelijk decoderen. soundfile geeft de GIL vrij tijdens
# het lezen, dus dit is echt sneller en niet alleen maar meer geheugen.
PARALLEL = 6


def lees_stembanden(jobmap: Path) -> list[dict]:
    status = json.loads((jobmap / "status.json").read_text(encoding="utf-8"))
    stembanden = status.get("stems") or []
    if not stembanden:
        raise SystemExit("Geen stembanden gevonden in status.json")
    # Zang altijd kanaal 1, ook bij nummers die voor deze regel zijn gescheiden.
    stembanden = engines.op_volgorde(stembanden)
    for stem in stembanden:
        pad = jobmap / "stems" / stem["bestand"]
        if not pad.exists():
            raise SystemExit(f"Stemband ontbreekt: {pad}")
        stem["pad"] = pad
    return stembanden


def meerkanaals(jobmap: Path, uit: Path) -> list[str]:
    """Eén WAV met elke stemband als eigen kanaal. Geeft de kanaalvolgorde terug."""
    import numpy as np
    import soundfile as sf

    stembanden = lees_stembanden(jobmap)

    def lees(stem):
        data, sr = sf.read(str(stem["pad"]), dtype="float32", always_2d=True)
        return data, sr

    with ThreadPoolExecutor(max_workers=min(PARALLEL, len(stembanden))) as pool:
        gelezen = list(pool.map(lees, stembanden))

    samplerate = gelezen[0][1]
    lengte = min(len(data) for data, _ in gelezen)
    # Vooraf aanmaken en per kanaal vullen: dat scheelt een kopie van het hele
    # bestand (bij een nummer van vier minuten is dat al snel 250 MB).
    matrix = np.empty((lengte, len(gelezen)), dtype="float32")
    for kanaal, (data, _) in enumerate(gelezen):
        # Elke stemband krijgt één kanaal; stereobanden worden naar mono gemixt.
        matrix[:, kanaal] = data[:lengte].mean(axis=1)
    # 16-bits, net als de stembanden: 24-bits zou er alleen nullen bij zetten en
    # het bestand een derde groter maken.
    sf.write(str(uit), matrix, samplerate, subtype="PCM_16", format="WAV")
    return [f"{i + 1}. {s['naam']} ({s['slot']})" for i, s in enumerate(stembanden)]


def tracks(jobmap: Path, uit: Path) -> int:
    """Matroska met één benoemde audiotrack per stemband."""
    ffmpeg = paden.hulpmiddel("ffmpeg")
    if not ffmpeg:
        sys.stderr.write("ffmpeg niet gevonden; losse tracks kunnen niet gemaakt worden.\n")
        return 1
    stembanden = lees_stembanden(jobmap)
    commando = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for stem in stembanden:
        commando += ["-i", str(stem["pad"])]
    for i in range(len(stembanden)):
        commando += ["-map", f"{i}:a"]
    for i, stem in enumerate(stembanden):
        commando += [f"-metadata:s:a:{i}", f"title={stem['naam']}"]
        commando += [f"-metadata:s:a:{i}", "language=dut"]
    # Kopiëren in plaats van opnieuw coderen: de stembanden zijn al FLAC en
    # Matroska kan FLAC dragen, dus dit is verliesvrij en een stuk sneller.
    commando += ["-c:a", "copy", "-f", "matroska", str(uit)]
    uitgang = subprocess.run(commando, capture_output=True, text=True)
    if uitgang.returncode != 0:
        # Terugvallen op opnieuw coderen: sommige ffmpeg-builds weigeren de
        # combinatie van gekopieerde FLAC en losse tracktitels.
        sys.stderr.write(uitgang.stderr)
        commando[commando.index("-c:a") + 1] = "flac"
        uitgang = subprocess.run(commando, capture_output=True, text=True)
        if uitgang.returncode != 0:
            sys.stderr.write(uitgang.stderr)
            return uitgang.returncode
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bundel de stembanden van een nummer.")
    parser.add_argument("--jobmap", required=True, type=Path)
    parser.add_argument("--modus", required=True, choices=["meerkanaals", "tracks"])
    parser.add_argument("--uit", required=True, type=Path)
    args = parser.parse_args(argv)

    args.uit.parent.mkdir(parents=True, exist_ok=True)
    tijdelijk = args.uit.with_name(args.uit.name + ".deel")
    kanalen: list[str] = []
    if args.modus == "meerkanaals":
        kanalen = meerkanaals(args.jobmap, tijdelijk)
        code = 0
    else:
        code = tracks(args.jobmap, tijdelijk)
    if code != 0:
        return code
    tijdelijk.replace(args.uit)
    if kanalen:
        # De volgorde ernaast leggen, zodat je hem later terugvindt.
        args.uit.with_suffix(args.uit.suffix + ".kanalen.txt").write_text(
            "\n".join(kanalen) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
