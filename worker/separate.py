#!/usr/bin/env python3
"""Achtergrondwerker van Stemmenkast: splitst één nummer in 12 stembanden.

Draait in de .venv van het project (daar zit torch + het `deformer`-pakket in).
Wordt als los proces gestart door server.py, zodat de webserver zelf geen
zware bibliotheken hoeft te importeren.

Gebruik:
    python worker/separate.py --input nummer.mp3 --outdir <map> \
        --ckpt <checkpoint.pt> [--overlap 0.5] [--batch-size 1] [--device cpu]

Schrijft per stem een .wav in <map>/stems/ en een <map>/status.json met de
voortgang, zodat de server (en de pagina) kan meelezen.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Naam -> Nederlandse weergavenaam. Bewust hier, niet in de server: de worker is
# de enige plek die de modeluitvoer ziet.
SLOTS: list[str] = [
    "drums", "bass", "vocals", "piano", "ac_guitar", "e_guitar",
    "wind", "pitched_perc", "keys", "sitar", "sfx", "strings",
]
WEERGAVE: dict[str, str] = {
    "drums": "Drums",
    "bass": "Bas",
    "vocals": "Zang",
    "piano": "Piano",
    "ac_guitar": "Akoestische gitaar",
    "e_guitar": "Elektrische gitaar",
    "wind": "Blaasinstrumenten",
    "pitched_perc": "Gestemd percussie",
    "keys": "Toetsen",
    "sitar": "Sitar",
    "sfx": "Effecten",
    "strings": "Strijkers",
}


def schrijf_status(pad: Path, **velden) -> None:
    """Schrijf de voortgang atomair weg (de server leest dit bestand)."""
    tijdelijk = pad.with_suffix(".tmp")
    inhoud = {"bijgewerkt": time.time(), **velden}
    try:
        tijdelijk.write_text(json.dumps(inhoud), encoding="utf-8")
        os.replace(tijdelijk, pad)
    except OSError:
        pass


def lees_duur_seconden(pad: Path) -> float:
    """Duur van het audiobestand via soundfile; 0.0 als het niet lukt."""
    try:
        import soundfile as sf

        info = sf.info(str(pad))
        if info.frames and info.samplerate:
            return float(info.frames) / float(info.samplerate)
    except Exception:
        pass
    return 0.0


def _maak_preview(bron: Path, doel: Path) -> None:
    """Kleine MP3-versie van een stemband voor de speler in de browser."""
    import subprocess

    try:
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(bron),
             "-ac", "2", "-b:a", "192k", str(doel)],
            capture_output=True, timeout=900,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="12-stem scheiding met DeFormer.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--outdir", required=True, type=Path)
    parser.add_argument("--ckpt", required=True, type=Path)
    parser.add_argument("--overlap", type=float, default=0.5)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args(argv)

    stems_map = args.outdir / "stems"
    stems_map.mkdir(parents=True, exist_ok=True)
    status_pad = args.outdir / "status.json"

    duur = lees_duur_seconden(args.input)
    schrijf_status(status_pad, fase="laden", procent=1, duur=duur,
                   melding="Model laden…")

    t0 = time.time()
    try:
        import zuinig

        # Stukgewijze aandacht/fusie houdt de geheugenpiek laag; zie worker/zuinig.py.
        zuinig.activeer(batch=int(os.environ.get("STEMKAST_ZUINIG", "4")))

        from deformer import Separator, load_model, read_audio, write_audio
    except Exception as fout:  # pragma: no cover - installatieprobleem
        schrijf_status(status_pad, fase="fout", procent=0,
                       melding=f"Kon DeFormer niet laden: {fout}")
        return 2

    model = load_model(str(args.ckpt), device=args.device)
    separator = Separator(model, overlap=args.overlap, batch_size=args.batch_size)

    audio, samplerate = read_audio(args.input)

    # Vensters tellen en de forward-pass omwikkelen zodat we onderweg voortgang
    # kunnen wegschrijven -- het model zelf kent geen terugkoppeling.
    seg = int(separator.cfg.segment_samples)
    hop = max(1, int(round(seg * (1 - separator.overlap))))
    lengte = int(audio.shape[-1])
    n_vensters = max(1, len(range(0, max(lengte - seg, 0) + 1, hop)) + (1 if lengte > seg else 0))
    teller = {"klaar": 0}

    originele_forward = model.forward

    def met_voortgang(chunks):  # type: ignore[no-untyped-def]
        uit = originele_forward(chunks)
        teller["klaar"] += 1
        procent = min(90, int(5 + 85 * teller["klaar"] / max(n_vensters, 1)))
        verstreken = time.time() - t0
        rest = ""
        if teller["klaar"] >= 1:
            per_venster = verstreken / teller["klaar"]
            seconden = int(per_venster * max(n_vensters - teller["klaar"], 0))
            if seconden > 0:
                rest = f" · nog ±{seconden // 60}:{seconden % 60:02d}"
        schrijf_status(status_pad, fase="scheiden", procent=procent, duur=duur,
                       vensters=n_vensters, klaar=teller["klaar"],
                       melding=f"Scheiden… venster {teller['klaar']}/{n_vensters}{rest}")
        return uit

    model.forward = met_voortgang  # type: ignore[assignment]

    try:
        resultaat = separator.separate(audio, samplerate)
    except Exception as fout:  # pragma: no cover - runtimeprobleem
        schrijf_status(status_pad, fase="fout", procent=0,
                       melding=f"Scheiden mislukt: {fout}")
        return 3
    finally:
        model.forward = originele_forward  # type: ignore[assignment]

    schrijf_status(status_pad, fase="schrijven", procent=94, duur=duur,
                   melding="Stembanden wegschrijven…")

    # Stembanden als FLAC (verliesvrij, en stille banden comprimeren bijna weg)
    # voor download, plus een MP3-preview voor de mengpaneel-speler in de
    # browser -- die streamt, terwijl een volledig gedecodeerde Float32-buffer
    # per stemband honderden MB's zou kosten.
    mp3_map = args.outdir / "stems_mp3"
    mp3_map.mkdir(parents=True, exist_ok=True)
    uitvoer = []
    for naam in SLOTS:
        if naam not in resultaat:
            continue
        doel = stems_map / f"{naam}.flac"
        write_audio(doel, resultaat[naam], samplerate, subtype="PCM_16")
        mp3 = mp3_map / f"{naam}.mp3"
        _maak_preview(doel, mp3)
        uitvoer.append({
            "slot": naam,
            "naam": WEERGAVE.get(naam, naam),
            "bestand": f"{naam}.flac",
            "grootte": doel.stat().st_size,
        })

    schrijf_status(status_pad, fase="klaar", procent=100, duur=duur,
                   melding="Klaar", seconden=round(time.time() - t0, 1),
                   stems=uitvoer, samplerate=samplerate)
    return 0


if __name__ == "__main__":
    sys.exit(main())
