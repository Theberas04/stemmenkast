#!/usr/bin/env python3
"""Maakt een ZIP van de Windows-app (of van de CUDA-bibliotheken) en controleert hem.

    python scripts/maak-zip.py dist/Stemmenkast Stemmenkast-Windows.zip
    python scripts/maak-zip.py dist/gpu-bib Stemmenkast-GPU-bibliotheken.zip bibliotheken

De controle is de moeite: een ZIP zonder de exe, zonder de pagina of zonder de
werkerscripts ziet er hetzelfde uit als een goede, en dat merk je pas bij de
gebruiker. Daarom wordt de inhoud hier hard nagerekend.

De GPU-versie komt in twee delen. Samen zijn ze groter dan de 2 GB die GitHub
voor een release-asset toestaat, en snijden in de CUDA-bibliotheken is niet
veilig: cuDNN, cuBLAS, cuFFT, cuRAND, cuSPARSE, NCCL en NVSHMEM staan allemaal in
de keten van libtorch_cuda. Dus laten we alles heel en splitsen we het bestand.
"""
from __future__ import annotations

import fnmatch
import sys
import zipfile
from pathlib import Path

# Wat er in de bundel moet zitten. Paden relatief aan de meegegeven map; een
# patroon met een * wordt als glob gezien.
#
# paden.py en de andere modules zitten in het PYZ-archief van PyInstaller en
# bestaan niet als los bestand; de werkers en de pagina worden als gegevens
# meegebundeld en dus wel.
NODIG: dict[str, list[str]] = {
    "app": [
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
    ],
    "bibliotheken": [
        # Waar PyInstaller ze ook neerzet: het zijn de DLL's van NVIDIA. Een
        # vaste map werkt niet -- die bleek per versie te verschillen.
        "*cudnn*.dll",
        "*cublas*.dll",
        "*cufft*.dll",
    ],
}


def zoek(namen: list[str], patroon: str) -> bool:
    if "*" in patroon:
        return any(fnmatch.fnmatch(n, patroon) for n in namen)
    return patroon in namen


# GitHub weigert release-assets boven de 2 GB; daar liep de eerste GPU-bouw op
# stuk. Deze grens staat hier zodat de bouw het meldt in plaats van dat de upload
# er pas op klapt.
LIMIET = 2 * 1024**3


def maak(bron: Path, uit: Path, soort: str = "app") -> int:
    if not bron.is_dir():
        print(f"Map ontbreekt: {bron}", file=sys.stderr)
        return 1
    if soort == "app" and not (bron / "Stemmenkast.exe").exists():
        print(f"Stemmenkast.exe ontbreekt in {bron}", file=sys.stderr)
        return 1
    bestanden = sorted(p for p in bron.rglob("*") if p.is_file())
    with zipfile.ZipFile(uit, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for pad in bestanden:
            zf.write(pad, pad.relative_to(bron).as_posix())
    with zipfile.ZipFile(uit) as zf:
        kapot = zf.testzip()
        if kapot is not None:
            print(f"ZIP is beschadigd bij {kapot}", file=sys.stderr)
            return 1
        namen = zf.namelist()
    ontbreekt = [n for n in NODIG.get(soort, NODIG["app"]) if not zoek(namen, n)]
    if ontbreekt:
        print(f"In de ZIP ({soort}) ontbreekt: " + ", ".join(ontbreekt), file=sys.stderr)
        print("(eerste 20 namen: " + ", ".join(sorted(namen)[:20]) + ")", file=sys.stderr)
        return 1
    mb = uit.stat().st_size / 1048576
    print(f"ZIP klaar: {uit} ({soort}) -- {mb:.1f} MB, {len(namen)} bestanden, "
          f"{len(bestanden)} bestanden uit {bron}")
    if uit.stat().st_size > LIMIET:
        # 3 betekent: wel gemaakt, maar te groot voor een release-asset. De
        # bouwstraat kan hem dan in twee delen splitsen.
        print(f"Let op: {mb:.0f} MB is groter dan de {LIMIET / 1048576:.0f} MB die "
              f"GitHub voor een release-asset toestaat.", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        raise SystemExit(2)
    soort = sys.argv[3] if len(sys.argv) == 4 else "app"
    raise SystemExit(maak(Path(sys.argv[1]), Path(sys.argv[2]), soort))
