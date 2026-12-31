#!/usr/bin/env python3
"""Paden en hulpmiddelen die zowel los als in de Windows-bundel werken.

Los (broncode) staat alles in de projectmap en komen de gegevens in ``./media``.
In de Windows-app (PyInstaller) zitten de programmabestanden in de bundel, maar
horen de gegevens -- nummers, database, modellen -- in een map van de gebruiker:
``%LOCALAPPDATA%\\Stemmenkast``. Anders schrijft de app in Program Files, en dat
mag Windows niet.

Dezelfde module regelt de twee dingen die in een bundel anders gaan:

* ``werker_commando`` -- een los werkerproces start normaal met de python uit de
  virtuele omgeving, maar in de bundel is er geen python meer: dan start de app
  zichzelf opnieuw met ``--werk <script>``.
* ``hulpmiddel`` -- ffmpeg en ffprobe, uit de omgeving, de bundel of PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAAM = "Stemmenkast"


def is_bevroren() -> bool:
    """Draaien we uit een PyInstaller-bundel?"""
    return bool(getattr(sys, "frozen", False))


def basis_map() -> Path:
    """Waar de programmabestanden staan (``public/``, ``worker/``)."""
    if is_bevroren():
        binnen = getattr(sys, "_MEIPASS", None)
        if binnen:
            return Path(str(binnen))
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundel_map() -> Path:
    """De map waarin de app is uitgepakt -- waar ``Stemmenkast.exe`` staat.

    In een PyInstaller-bundel is dat niet dezelfde map als ``basis_map()``: die
    wijst naar ``_internal``. De ZIP van de kaart-bibliotheken laat zijn paden
    vanaf de uitgepakte map lopen (``_internal/torch/lib/...``), dus het uitpakken
    moet vanaf hier gebeuren en niet vanaf ``_MEIPASS``.
    """
    if is_bevroren():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_map() -> Path:
    """Schrijfbare map voor nummers, database en modellen."""
    if not is_bevroren():
        return basis_map()
    omgeving = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    basis = Path(omgeving) if omgeving else Path.home()
    return basis / APP_NAAM


def _bij_de_bundel(naam: str) -> Path | None:
    """Zoek een meegeleverd programma naast de exe of in de bundel."""
    kaarten = [basis_map() / naam, basis_map() / "vendor" / naam,
               basis_map() / "imageio_ffmpeg" / "binaries" / naam]
    if is_bevroren():
        kaarten.append(Path(sys.executable).resolve().parent / naam)
    for pad in kaarten:
        if pad.is_file():
            return pad
    # imageio-ffmpeg zet zijn binary onder een naam met een versie erin
    for patroon in (f"**/{naam}", f"**/{Path(naam).stem}-*.exe", f"**/{Path(naam).stem}*"):
        for pad in sorted(basis_map().glob(patroon)):
            if pad.is_file():
                return pad
    return None


def hulpmiddel(naam: str) -> str | None:
    """Vind ffmpeg of ffprobe: omgevingsvariabele, bundel, PATH, imageio.

    Geeft ``None`` als het programma nergens te vinden is; de aanroeper hoort
    dan een duidelijke melding te geven in plaats van te crashen.
    """
    uit_omgeving = os.environ.get(f"STEMKAST_{naam.upper()}") or os.environ.get(naam.upper())
    if uit_omgeving and Path(uit_omgeving).exists():
        return uit_omgeving
    exe = f"{naam}.exe" if os.name == "nt" else naam
    eigen = _bij_de_bundel(exe)
    if eigen:
        return str(eigen)
    op_pad = shutil.which(naam)
    if op_pad:
        return op_pad
    if naam == "ffmpeg":
        # imageio-ffmpeg levert wel ffmpeg maar geen ffprobe; die laatste houdt
        # zijn eigen terugvalpad (duur via soundfile).
        try:  # pragma: no cover - alleen in de bundel
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return None
    return None


def python_van_omgeving() -> Path:
    """De python voor de werkers (alleen als we los draaien).

    Eerst STEMKAST_PY, dan de virtuele omgeving van het project, en anders de
    python die ons zelf draait -- zo werkt het ook in een kale installatie en in
    de bouwstraat, waar geen .venv staat.
    """
    eigen = os.environ.get("STEMKAST_PY")
    if eigen:
        return Path(os.path.abspath(eigen))
    for naam in ("python", "python3"):
        pad = basis_map() / ".venv" / "bin" / naam
        if pad.exists():
            return pad
    schil = basis_map() / ".venv" / "Scripts" / "python.exe"
    if schil.exists():
        return schil
    return Path(sys.executable)


def werker_commando(script: str, argumenten: list[str]) -> list[str]:
    """Het commando dat één werker start.

    In de bundel is er geen aparte python: dan start de app zichzelf opnieuw met
    ``--werk <script>`` en neemt het toegangspunt het over.
    """
    if is_bevroren():
        return [sys.executable, "--werk", script, *argumenten]
    return [str(python_van_omgeving()), str(basis_map() / "worker" / script), *argumenten]


def werker_bestand(script: str) -> Path:
    """Waar het werkerscript staat (de bundel of de projectmap)."""
    return basis_map() / "worker" / script


_KAART: str | None = None


def grafische_kaart() -> str:
    """Naam van de grafische kaart, of leeg als die er niet is.

    Bewust buiten torch om: de processorversie van torch ziet een grafische kaart
    niet, en dan zou de app 'geen' zeggen terwijl er wel een in de kast zit. We
    vragen het het systeem zelf. Het antwoord wordt onthouden -- op Windows kost
    dit een processtart van een paar tienden van een seconde.
    """
    global _KAART
    if _KAART is not None:
        return _KAART
    _KAART = _vraag_kaart()
    return _KAART


def _vraag_kaart() -> str:
    if os.name == "nt":
        opdrachten = [
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-CimInstance Win32_VideoController | "
             "Select-Object -ExpandProperty Name) -join '; '"],
            ["wmic", "path", "win32_VideoController", "get", "name"],
        ]
    else:
        opdrachten = [
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            ["sh", "-c", "lspci 2>/dev/null | grep -Ei 'vga|3d' | cut -d: -f3-"],
        ]
    for opdracht in opdrachten:
        try:
            uit = subprocess.run(opdracht, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            continue
        if uit.returncode != 0:
            continue
        regels = [r.strip(" .") for r in (uit.stdout or "").replace("\r", "").splitlines()]
        regels = [r for r in regels if r and r.lower() not in ("name",)]
        if regels:
            return "; ".join(dict.fromkeys(regels))
    return ""

