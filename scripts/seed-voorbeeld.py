#!/usr/bin/env python3
"""Voorbeeldinhoud voor schermafbeeldingen en demonstraties.

LET OP: dit script maakt **geen** echte modeluitvoer. Het bouwt een korte clip
met ffmpeg en zet twaalf bandgefilterde kopieen als stembanden neer, zodat het
mengpaneel en de spelers te zien zijn op een machine waarop het DeFormer-model
niet in het geheugen past. Gebruik voor echte stembanden `scripts/seed-demo.py`
(dat uploadt via de API en laat het model draaien).

    python3 scripts/seed-voorbeeld.py --data-dir ./media --stop-server-eerst
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SLOTS = [
    ("drums", "Drums", "highpass=f=250,lowpass=f=6000"),
    ("bass", "Bas", "lowpass=f=200"),
    ("vocals", "Zang", "bandpass=f=1200:width_type=h:w=900"),
    ("piano", "Piano", "bandpass=f=520:width_type=h:w=500"),
    ("ac_guitar", "Akoestische gitaar", "bandpass=f=300:width_type=h:w=300"),
    ("e_guitar", "Elektrische gitaar", "bandpass=f=800:width_type=h:w=500"),
    ("wind", "Blaasinstrumenten", "bandpass=f=700:width_type=h:w=400"),
    ("pitched_perc", "Gestemd percussie", "highpass=f=3000"),
    ("keys", "Toetsen", "bandpass=f=440:width_type=h:w=200"),
    ("sitar", "Sitar", "bandpass=f=1500:width_type=h:w=300"),
    ("sfx", "Effecten", "highpass=f=8000"),
    ("strings", "Strijkers", "bandpass=f=250:width_type=h:w=250"),
]

VOORBEELD = ("Werdens Studio", "Voorbeeldmix", 24)


def maak_clip(doel: Path, duur: int) -> None:
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"sine=frequency=110:duration={duur}",
        "-f", "lavfi", "-i", f"sine=frequency=330:duration={duur}",
        "-f", "lavfi", "-i", f"sine=frequency=660:duration={duur}",
        "-f", "lavfi", "-i", f"anoisesrc=d={duur}:c=pink:a=0.3",
        "-filter_complex",
        "[0][1][2][3]amix=inputs=4:normalize=0,volume=0.6,aecho=0.8:0.7:60|120:0.3|0.2[uit]",
        "-map", "[uit]", "-ac", "2", "-ar", "44100", str(doel),
    ], check=True)


def filter_stem(bron: Path, doel: Path, filterketen: str) -> None:
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(bron),
        "-af", filterketen, "-ac", "2", str(doel),
    ], check=True)


def mp3_van(bron: Path, doel: Path) -> None:
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(bron),
        "-ac", "2", "-b:a", "192k", str(doel),
    ], check=True)


def duur_van(pad: Path) -> float:
    uit = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(pad)],
                         capture_output=True, text=True)
    try:
        return round(float(uit.stdout.strip()), 2)
    except ValueError:
        return 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="./media")
    ap.add_argument("--db", default=None, help="anders <data-dir>/stemmenkast.db")
    ap.add_argument("--titel", default=VOORBEELD[1])
    ap.add_argument("--artiest", default=VOORBEELD[0])
    ap.add_argument("--duur", type=int, default=VOORBEELD[2])
    args = ap.parse_args()

    data = Path(args.data_dir).resolve()
    db = Path(args.db) if args.db else data / "stemmenkast.db"
    data.mkdir(parents=True, exist_ok=True)
    nummers = data / "nummers"

    werk = Path(tempfile.mkdtemp(prefix="stemmenkast-voorbeeld-"))
    ruw = werk / "mix.wav"
    artiest, titel, duur = args.artiest, args.titel, args.duur
    print(f"Clip maken: {artiest} - {titel} ({duur}s, synthetisch, geen auteursrecht)")
    maak_clip(ruw, duur)

    verbinding = sqlite3.connect(str(db))
    verbinding.row_factory = sqlite3.Row
    cur = verbinding.execute(
        "INSERT INTO jobs (titel, artiest, bestand, origineel, duur, status, procent, melding,"
        " stems, seconden, aangemaakt, voltooid) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (titel, artiest, "", "origineel.wav", duur_van(ruw), "klaar", 100, "Klaar",
         "[]", 0, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
         time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
    job_id = cur.lastrowid
    map_ = nummers / str(job_id)
    (map_ / "stems").mkdir(parents=True, exist_ok=True)
    (map_ / "stems_mp3").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ruw, map_ / "origineel.wav")
    shutil.copyfile(ruw, map_ / "input.wav")

    stems = []
    for slot, naam, keten in SLOTS:
        flac = map_ / "stems" / f"{slot}.flac"
        mp3 = map_ / "stems_mp3" / f"{slot}.mp3"
        filter_stem(ruw, flac, keten)
        mp3_van(flac, mp3)
        stems.append({"slot": slot, "naam": naam, "bestand": f"{slot}.flac",
                      "grootte": flac.stat().st_size})
        print(f"  {naam:22s} {flac.stat().st_size/1048576:6.2f} MB")

    verbinding.execute("UPDATE jobs SET bestand=?, stems=? WHERE id=?",
                       (str(map_ / "input.wav"), json.dumps(stems), job_id))
    verbinding.commit()
    verbinding.close()
    shutil.rmtree(werk, ignore_errors=True)
    print(f"Voorbeeldnummer aangemaakt als job {job_id} (twaalf bandgefilterde stembanden).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
