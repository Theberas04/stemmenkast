#!/usr/bin/env python3
"""Haalt de kaart-bibliotheken op die niet in deze bundel zitten.

De Windows-bundel die je downloadt is de processor-versie: 221 MB, en daar zit
een complete torch in die overal op rekent. De CUDA-bibliotheken van NVIDIA --
cublas, cudnn, cufft, cusolver, cusparse, nvrtc -- zijn samen 1,75 GB en zitten
er bewust niet in. Die haalt de app op wanneer je je grafische kaart wil
gebruiken, want anders zit iedereen die ze nooit nodig heeft met die download.

Wat er precies bij moet staan in ``kaart-deel2.json``, dat de bouw heeft
meegegeven: per bestand het pad in de bundel, de grootte en de sha256. Dat
manifest zit ín de bundel, zodat de app zonder internet kan vertellen wat er
mist en hoe groot het is.

Dit is puur Python: geen torch, geen numpy. Het draait dus in de server, terwijl
de zware werker pas begint als de bestanden er staan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import paden  # noqa: E402

MANIFEST_NAAM = "kaart-deel2.json"
BLOK = 4 << 20
TIJDSLIMIET = 60


def manifest_pad(bundel: Path | None = None) -> Path:
    """Het manifest dat de bouw heeft meegegeven: ``_internal/kaart-deel2.json``.

    In de uitgepakte app staat het naast ``Stemmenkast.exe`` onder ``_internal``
    -- precies waar de ZIP zijn paden vanaf laat lopen. Zonder bundel (losse
    broncode, of de processor-versie van vóór deze splitsing) bestaat het niet en
    dan is deze hele toestand niet van toepassing.
    """
    return Path(bundel or paden.bundel_map()) / "_internal" / MANIFEST_NAAM


def lees_manifest(bundel: Path | None = None) -> dict | None:
    """Wat de kaart toevoegt, of None als deze bundel dat niet kent."""
    pad = manifest_pad(bundel)
    if not pad.is_file():
        return None
    try:
        gegevens = json.loads(pad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return gegevens if isinstance(gegevens, dict) else None


def sha256(pad: Path) -> str:
    som = hashlib.sha256()
    with open(pad, "rb") as bestand:
        while True:
            blok = bestand.read(BLOK)
            if not blok:
                break
            som.update(blok)
    return som.hexdigest()


def _aanwezig(bundel: Path, item: dict) -> bool:
    """Staat dit bestand er al, met de goede grote?

    Op grootte en niet op hash: dit wordt bij elke paginaweergave gevraagd, en
    een halve gigabyte hashen om een knop te tonen is te duur. De hash wordt
    gebruikt bij het ophalen zelf, waar het er echt toe doet.
    """
    pad = bundel / str(item.get("pad") or "")
    try:
        return pad.is_file() and pad.stat().st_size == int(item.get("grootte") or -1)
    except OSError:
        return False


def stand(bundel: Path | None = None) -> dict:
    """Hoe staat het met de kaart-bibliotheken in deze bundel?

    ``van_toepassing`` is onwaar als deze bundel geen kaart-deel kent -- de
    processor-versie van vroeger, of een kale broncode-map.
    """
    bundel = Path(bundel or paden.bundel_map())
    manifest = lees_manifest(bundel)
    if not manifest or not (manifest.get("deel2") or {}).get("bestanden"):
        return {"van_toepassing": False, "nodig": False}
    deel2 = manifest["deel2"]
    bestanden = deel2["bestanden"]
    aanwezig = sum(1 for item in bestanden if _aanwezig(bundel, item))
    return {
        "van_toepassing": True,
        "nodig": aanwezig < len(bestanden),
        "bestanden": len(bestanden),
        "aanwezig": aanwezig,
        "grootte": int(deel2.get("grootte") or 0),
        "uitgepakt": int(deel2.get("uitgepakt") or 0),
        "url": str(deel2.get("url") or ""),
        "versie": str(manifest.get("versie") or ""),
    }


def _haal_bestand(bron: str, doel: Path, voortgang=None) -> None:
    """Download naar ``doel``, of kopieer een bestand dat er al staat.

    ``bron`` mag ook een gewoon pad zijn (of ``file://``): dan valt er niets te
    downloaden. Dat is voor de bouwstraat, die de splitsing bewijst zonder
    internet, en voor een gebruiker die het bestand liever zelf ophaalt.
    """
    if bron.startswith("file://"):
        bron = bron[7:]
    if "://" not in bron:
        shutil.copyfile(bron, doel)
        if voortgang:
            grootte = doel.stat().st_size
            voortgang(grootte, grootte)
        return
    verzoek = urllib.request.Request(bron, headers={"User-Agent": "Stemmenkast"})
    with urllib.request.urlopen(verzoek, timeout=TIJDSLIMIET) as antwoord:  # noqa: S310
        totaal = int(antwoord.headers.get("Content-Length") or 0)
        gedaan = 0
        with open(doel, "wb") as uit:
            while True:
                blok = antwoord.read(BLOK)
                if not blok:
                    break
                uit.write(blok)
                gedaan += len(blok)
                if voortgang:
                    voortgang(gedaan, totaal)


def haal(bundel: Path | None = None, voortgang=None, url: str | None = None) -> dict:
    """Haal de kaart-bibliotheken op, controleer ze en zet ze op hun plek.

    De volgorde is bewust voorzichtig: eerst alles binnenhalen en narekenen, dan
    pas iets aan de bundel veranderen. Een half uitgepakte bibliotheek is erger
    dan geen bibliotheek -- dan start torch niet meer en werkt ook de processor
    niet meer.

    ``voortgang`` wordt aangeroepen als ``voortgang(fase, gedaan, totaal)`` met
    fase een van ``downloaden``, ``uitpakken``, ``controleren``, ``plaatsen``.
    """
    bundel = Path(bundel or paden.bundel_map())
    manifest = lees_manifest(bundel)
    if not manifest:
        raise RuntimeError(f"geen {MANIFEST_NAAM} in de bundel: dit is geen app met een kaart-deel")
    deel2 = manifest.get("deel2") or {}
    bestanden = deel2.get("bestanden") or []
    if not bestanden:
        raise RuntimeError("het manifest noemt geen bestanden")
    adres = url or str(deel2.get("url") or "")
    if not adres:
        raise RuntimeError("het manifest heeft geen downloadadres")
    verwachte_zip = str(deel2.get("sha256") or "")

    werkmap = Path(tempfile.mkdtemp(prefix="stemmenkast-kaart-"))
    try:
        zip_pad = werkmap / "deel2.zip"
        if voortgang:
            voortgang("downloaden", 0, int(deel2.get("grootte") or 0))
        _haal_bestand(adres, zip_pad,
                      lambda gedaan, totaal: voortgang("downloaden", gedaan, totaal) if voortgang else None)
        if voortgang:
            voortgang("controleren", 0, len(bestanden))
        if verwachte_zip and sha256(zip_pad) != verwachte_zip:
            raise RuntimeError("het gedownloade bestand is niet wat de bouw heeft gemaakt "
                               "(sha256 klopt niet)")

        uitpak = werkmap / "uit"
        uitpak.mkdir()
        with zipfile.ZipFile(zip_pad) as pak:
            pak.extractall(uitpak)

        # Eerst alles narekenen voordat er iets in de bundel verandert.
        for nummer, item in enumerate(bestanden, 1):
            pad = uitpak / str(item["pad"])
            if not pad.is_file():
                raise RuntimeError(f"ontbreekt in het gedownloade bestand: {item['pad']}")
            if pad.stat().st_size != int(item["grootte"]):
                raise RuntimeError(f"verkeerde grootte voor {item['pad']}")
            if sha256(pad) != item["sha256"]:
                raise RuntimeError(f"verkeerde inhoud voor {item['pad']}")
            if voortgang:
                voortgang("controleren", nummer, len(bestanden))

        for nummer, item in enumerate(bestanden, 1):
            bron = uitpak / str(item["pad"])
            doel = bundel / str(item["pad"])
            doel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bron, doel)
            if voortgang:
                voortgang("plaatsen", nummer, len(bestanden))

        # Bestanden die alleen in de processor-versie stonden horen nu weg; de
        # kaart-versie heeft ze niet, en een oude module ernaast kan juist voor
        # verwarring zorgen.
        for relatief in deel2.get("weg") or []:
            oude = bundel / str(relatief)
            try:
                if oude.is_file():
                    oude.unlink()
            except OSError:
                pass
    finally:
        shutil.rmtree(werkmap, ignore_errors=True)

    return stand(bundel)


def main(argv: list[str] | None = None) -> int:
    ontleder = argparse.ArgumentParser(description="Kaart-bibliotheken ophalen of tonen.")
    ontleder.add_argument("--bundel", type=Path, help="de uitgepakte app (standaard: deze)")
    ontleder.add_argument("--haal", action="store_true", help="echt ophalen")
    argumenten = ontleder.parse_args(argv)

    if argumenten.haal:
        def voortgang(fase: str, gedaan: int, totaal: int) -> None:
            if totaal:
                print(f"  {fase}: {100 * gedaan / totaal:5.1f}%  "
                      f"({gedaan / 1e6:.0f} van {totaal / 1e6:.0f} MB)")
            else:
                print(f"  {fase}: {gedaan}")
        nieuw = haal(argumenten.bundel, voortgang)
        print(json.dumps(nieuw, indent=2, ensure_ascii=False))
        return 0 if not nieuw.get("nodig") else 1

    print(json.dumps(stand(argumenten.bundel), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
