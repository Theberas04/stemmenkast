#!/usr/bin/env python3
"""Laat de app echt een nummer scheiden -- de proef op de som.

De zelftest bewijst dat de bundel de zware bibliotheken kan laden en de pagina
kan serveren. Dit bewijs is een maat zwaarder: hier gaat een echt audiobestand
door de motor, in een eigen werkerproces, en moeten de stembanden op schijf
verschijnen. Dat is precies het stuk dat in een bundel stuk kan zijn zonder dat
je het merkt.

    python scripts/proef-scheiding.py --basis http://127.0.0.1:8972
    python scripts/proef-scheiding.py --basis http://127.0.0.1:8972 --motor demucs --duur 10

Eindigt met code 0 en een regel met de uitslag, of code 1 en de reden.
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def maak_proefbestand(pad: Path, duur: float) -> None:
    """Een kort, eentonig bestand -- genoeg om elke stemband te vullen."""
    import numpy as np
    import soundfile as sf

    sr = 44100
    t = np.arange(int(sr * duur), dtype="float32") / sr
    toon = 0.2 * np.sin(2 * np.pi * 220 * t)
    tik = np.zeros_like(toon)
    tik[:: sr // 4] = 0.5  # een tik per kwart seconde: iets voor de drums
    stereo = np.stack([toon + tik, toon], axis=1).astype("float32")
    pad.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(pad), stereo, sr)


def multipart(velden: dict[str, str], bestandsnaam: str, inhoud: bytes) -> tuple[bytes, str]:
    grens = "----stemmenkast" + secrets.token_hex(8)
    delen: list[bytes] = []
    for naam, waarde in velden.items():
        delen.append(
            f'--{grens}\r\nContent-Disposition: form-data; name="{naam}"\r\n\r\n{waarde}\r\n'.encode()
        )
    delen.append(
        f'--{grens}\r\nContent-Disposition: form-data; name="bestand"; '
        f'filename="{bestandsnaam}"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
        + inhoud
        + b"\r\n"
    )
    delen.append(f"--{grens}--\r\n".encode())
    return b"".join(delen), f"multipart/form-data; boundary={grens}"


def haal_json(basis: str, pad: str, timeout: float = 10.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"{basis}{pad}", timeout=timeout) as antwoord:  # noqa: S310
            return json.loads(antwoord.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Laat de app een nummer scheiden.")
    parser.add_argument("--basis", default="http://127.0.0.1:8972")
    parser.add_argument("--motor", default="demucs")
    parser.add_argument("--duur", type=float, default=10.0)
    parser.add_argument("--wacht", type=float, default=900.0, help="seconden voor de scheiding")
    parser.add_argument("--werkmap", type=Path, default=Path("/tmp/sk/proef"))
    args = parser.parse_args(argv)

    # 1. is de app wakker?
    einde = time.time() + 120
    while time.time() < einde:
        if haal_json(args.basis, "/api/stems"):
            break
        time.sleep(1)
    else:
        print("DE APP ANTWOORDT NIET", file=sys.stderr)
        return 1

    # 2. een bestand aanbieden
    wav = args.werkmap / "proef.wav"
    maak_proefbestand(wav, args.duur)
    body, ctype = multipart({"bestandsnaam": "proef.wav", "motor": args.motor}, "proef.wav",
                            wav.read_bytes())
    verzoek = urllib.request.Request(f"{args.basis}/api/jobs", data=body, method="POST",
                                     headers={"Content-Type": ctype, "X-Stemmenkast": "1"})
    try:
        with urllib.request.urlopen(verzoek, timeout=300) as antwoord:  # noqa: S310
            job = json.loads(antwoord.read().decode("utf-8"))["job"]
    except urllib.error.HTTPError as fout:
        print(f"AANBIEDEN MISLUKT: {fout.code} {fout.read()[:300]!r}", file=sys.stderr)
        return 1
    print(f"opdracht {job['id']} aangemaakt ({args.motor})", flush=True)

    # 3. wachten tot de werker klaar is
    einde = time.time() + args.wacht
    laatste = ""
    while time.time() < einde:
        gegevens = haal_json(args.basis, f"/api/jobs/{job['id']}") or {}
        nieuwste = gegevens.get("job") or {}
        regel = f"{nieuwste.get('status')} {nieuwste.get('procent')}% {nieuwste.get('melding') or ''}"
        if regel != laatste:
            laatste = regel
            print("  " + regel, flush=True)
        if nieuwste.get("status") == "klaar":
            break
        if nieuwste.get("status") == "fout":
            print(f"SCHEIDEN MISLUKT: {nieuwste.get('fout')}", file=sys.stderr)
            return 1
        time.sleep(3)
    else:
        print(f"NIET KLAAR BINNEN {args.wacht:.0f} SECONDEN", file=sys.stderr)
        return 1

    # 4. de stembanden echt ophalen en nakijken
    gegevens = haal_json(args.basis, f"/api/jobs/{job['id']}") or {}
    stems = (gegevens.get("job") or {}).get("stems") or []
    if not stems:
        print("GEEN STEMBANDEN IN DE OPDRACHT", file=sys.stderr)
        return 1
    if len(stems) != len(gegevens.get("stems") or stems):
        print(f"ANDER AANTAL STEMBANDEN DAN VERWACHT: {len(stems)}", file=sys.stderr)
        return 1
    if stems[0].get("slot") != "vocals":
        print(f"DE ZANG STAAT NIET VOORAAN: {stems[0].get('slot')}", file=sys.stderr)
        return 1

    # het mengpaneel zelf ophalen: bewijst dat de server de stembanden serveert
    try:
        with urllib.request.urlopen(  # noqa: S310
                f"{args.basis}/api/jobs/{job['id']}/audio/{stems[0]['slot']}", timeout=60) as antwoord:
            eerste = antwoord.read()
    except urllib.error.HTTPError as fout:
        print(f"STEMBAND NIET OP TE HALEN: {fout.code}", file=sys.stderr)
        return 1
    if len(eerste) < 4000:
        print(f"STEMBAND IS TE KLEIN: {len(eerste)} bytes", file=sys.stderr)
        return 1

    namen = [f"{s['slot']}" for s in stems]
    print(f"GESLAAGD: {len(stems)} stembanden, zang vooraan, "
          f"eerste stemband {len(eerste)} bytes, volgorde {', '.join(namen)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
