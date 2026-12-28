#!/usr/bin/env python3
"""Maakt de ZIP van de Windows-app en controleert hem meteen.

    python scripts/maak-zip.py dist/Stemmenkast Stemmenkast-Windows.zip

De controle is de moeite: een ZIP zonder de exe, zonder de pagina of zonder de
werkerscripts ziet er hetzelfde uit als een goede, en dat merk je pas bij de
gebruiker. Daarom wordt de inhoud hier hard nagerekend.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

# Wat er in de bundel moet zitten. De paden zijn relatief aan de app-map.
# paden.py en de andere modules zitten in het PYZ-archief en bestaan niet als los
# bestand; de werkers en de pagina worden als gegevens meegebundeld en dus wel.
VERWACHT = [
    "Stemmenkast.exe",
    "_internal/public/index.html",
    "_internal/worker/separate.py",
    "_internal/worker/bundel.py",
    "_internal/worker/proef.py",
    "_internal/worker/engines.py",
    "_internal/worker/modellen.py",
    # de native muziekbibliotheek van soundfile: zonder deze start de app wel
    # maar kan hij geen enkel audiobestand lezen
    "_internal/_soundfile_data/libsndfile_x64.dll",
]


def maak(app: Path, uit: Path) -> int:
    if not app.is_dir():
        print(f"App-map ontbreekt: {app}", file=sys.stderr)
        return 1
    if not (app / "Stemmenkast.exe").exists():
        print(f"Stemmenkast.exe ontbreekt in {app}", file=sys.stderr)
        return 1
    bestanden = sorted(p for p in app.rglob("*") if p.is_file())
    with zipfile.ZipFile(uit, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for pad in bestanden:
            zf.write(pad, pad.relative_to(app).as_posix())
    with zipfile.ZipFile(uit) as zf:
        kapot = zf.testzip()
        if kapot is not None:
            print(f"ZIP is beschadigd bij {kapot}", file=sys.stderr)
            return 1
        namen = set(zf.namelist())
    ontbreekt = [n for n in VERWACHT if n not in namen]
    if ontbreekt:
        print("In de ZIP ontbreekt: " + ", ".join(ontbreekt), file=sys.stderr)
        print("(eerste 20 namen: " + ", ".join(sorted(namen)[:20]) + ")", file=sys.stderr)
        return 1
    mb = uit.stat().st_size / 1048576
    print(f"ZIP klaar: {uit} -- {mb:.1f} MB, {len(namen)} bestanden, "
          f"{len(bestanden)} bestanden uit {app}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(maak(Path(sys.argv[1]), Path(sys.argv[2])))
