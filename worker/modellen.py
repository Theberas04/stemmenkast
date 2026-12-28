#!/usr/bin/env python3
"""Zorg dat het DeFormer-checkpoint er staat, haal het anders op.

In de broncode staat het bestand in ``models/`` en haalt ``scripts/fetch-model.sh``
het op. In de Windows-app is dat niet meegebundeld (184 MB) en heeft de gebruiker
geen shell: dan haalt de werker het zelf op bij HuggingFace, met voortgang in
``status.json`` zodat de pagina laat zien dat er iets gebeurt.

De gewichten zijn CC-BY-NC 4.0 (Meta FAIR & Hebrew University) -- zie
ATTRIBUTION.md.
"""
from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

REPO = "facebook/DeFormer"
BASIS_URL = f"https://huggingface.co/{REPO}/resolve/main"
MINIMAAL = 1024 * 1024  # alles kleiner is een mislukte of onderbroken download


def is_compleet(pad: Path) -> bool:
    return pad.exists() and pad.stat().st_size >= MINIMAAL


def zorg_voor_checkpoint(pad: Path, naam: str, voortgang=None) -> Path:
    """Geef het pad naar het checkpoint; haal het op als het ontbreekt.

    ``voortgang(procent, melding)`` wordt tijdens het ophalen aangeroepen.
    """
    if is_compleet(pad):
        return pad
    pad.parent.mkdir(parents=True, exist_ok=True)

    def meld(procent: int, tekst: str) -> None:
        if voortgang:
            try:
                voortgang(procent, tekst)
            except Exception:
                pass

    # Eerst huggingface_hub: dat hervat een onderbroken download en gebruikt de
    # cache. Lukt dat niet, dan gewoon met de hand.
    try:  # pragma: no cover - netwerkpad
        from huggingface_hub import hf_hub_download

        meld(2, f"{naam} ophalen…")
        bron = hf_hub_download(repo_id=REPO, filename=naam)
        tijdelijk = pad.with_suffix(pad.suffix + ".deel")
        shutil.copyfile(bron, tijdelijk)
        tijdelijk.replace(pad)
        meld(8, "Checkpoint opgehaald")
        return pad
    except Exception as fout:
        sys.stderr.write(f"[stemmenkast] huggingface_hub lukte niet ({fout}); met de hand.\n")

    url = f"{BASIS_URL}/{naam}"
    tijdelijk = pad.with_suffix(pad.suffix + ".deel")
    meld(2, f"{naam} ophalen…")
    with urllib.request.urlopen(url, timeout=120) as antwoord:  # noqa: S310
        totaal = int(antwoord.headers.get("content-length") or 0)
        gehad = 0
        with open(tijdelijk, "wb") as uit:
            while True:
                blok = antwoord.read(1024 * 1024)
                if not blok:
                    break
                uit.write(blok)
                gehad += len(blok)
                if totaal:
                    procent = min(98, int(2 + 96 * gehad / totaal))
                    meld(procent, f"{naam} ophalen… {procent}%")
    if not is_compleet(tijdelijk):
        tijdelijk.unlink(missing_ok=True)
        raise RuntimeError(f"De download van {naam} bleef te klein; probeer het opnieuw.")
    tijdelijk.replace(pad)
    meld(98, "Checkpoint opgehaald")
    return pad
