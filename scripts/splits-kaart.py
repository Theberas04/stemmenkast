#!/usr/bin/env python3
"""Splitst de Windows-bundel in de app en wat de grafische kaart toevoegt.

De kaart-bundel is bijna 2 GB en dat is vrijwel allemaal NVIDIA: cuBLAS, cuDNN,
cuFFT, cuSOLVER, cuSPARSE, nvrtc. De processor-bundel is 221 MB en rekent
overal. Wat de kaart toevoegt hoeft dus niet in het bestand dat de gebruiker
downloadt: de app haalt het zelf op wanneer hij de kaart wil gebruiken.

Dat kan alleen omdat beide bundels dezelfde app zijn: de kaart-versie is de
processor-versie met een andere torch erin. Deel 1 is daarom de complete
processor-bundel en deel 2 precies de bestanden die in de kaart-bundel anders
zijn. Samen zijn ze de kaart-bundel -- en dat wordt hier ook nagerekend, want
een splitsing die net niet klopt merk je pas bij de gebruiker.

    python scripts/splits-kaart.py dist-cpu/Stemmenkast dist-cuda/Stemmenkast uit \\
        --basis-url https://github.com/Theberas04/stemmenkast/releases/download/windows-build

Levert op:

    uit/Stemmenkast-Windows.zip       deel 1 -- de app (rekent op de processor)
    uit/Stemmenkast-Kaart-Deel2.zip   deel 2 -- wat de kaart toevoegt
    uit/kaart-deel2.json              het manifest (ook een kopie in de bundel)

Let op: ``torch_cuda.dll`` heeft geen uitgestelde imports. Alles wat daarin
genoemd wordt (cublas, cublasLt, cudnn64_9, cufft, cusolver, cusparse, nvrtc)
wordt bij het laden opgeëist, en ``torch_python.dll`` eist ``torch_cuda.dll``.
Een bundel zonder die bestanden kan dus niet eens ``import torch`` doen -- en dat
is precies waarom deel 1 de *processor*-bundel is en niet de kaart-bundel met wat
bestanden eruit gesloopt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
BLOK = 4 << 20

# Het manifest dat de app in zijn bundel vindt. Het staat hier zodat het niet als
# 'alleen in de processor-versie' gezien wordt en dus niet door de app verwijderd.
MANIFEST_NAAM = "kaart-deel2.json"
MANIFEST_IN_BUNDEL = Path("_internal") / MANIFEST_NAAM


def sha256(pad: Path) -> str:
    som = hashlib.sha256()
    with open(pad, "rb") as bestand:
        while True:
            blok = bestand.read(BLOK)
            if not blok:
                break
            som.update(blok)
    return som.hexdigest()


def inventaris(bundel: Path) -> dict[str, tuple[int, str]]:
    """Alle bestanden in de bundel met hun grootte en sha256."""
    uit: dict[str, tuple[int, str]] = {}
    for pad in sorted(bundel.rglob("*")):
        if pad.is_file():
            uit[pad.relative_to(bundel).as_posix()] = (pad.stat().st_size, sha256(pad))
    return uit


def vergelijk(cpu: dict, kaart: dict) -> tuple[list[str], list[str]]:
    """Wat moet erbij/vervangen worden, en wat moet weg?

    Vergelijken op inhoud (sha256), niet op naam: een bestand met dezelfde naam
    kan een andere torch-variant zijn -- ``torch_cpu.dll`` verschilt bijvoorbeeld
    echt tussen de twee bouwen.
    """
    bij = sorted(p for p, waarde in kaart.items()
                 if p not in cpu or cpu[p] != waarde)
    weg = sorted(p for p in cpu if p not in kaart)
    return bij, weg


def maak_zip(bron: Path, uit: Path, soort: str) -> int:
    """Pakken met dezelfde machine als de gewone bouw (die controleert ook)."""
    commando = [sys.executable, str(HIER / "maak-zip.py"), str(bron), str(uit), soort]
    return subprocess.call(commando)


def maak_deel2(kaart: Path, paden: list[str], uit: Path) -> None:
    """Deel 2 bevat alleen wat de kaart toevoegt, met de paden zoals in de bundel."""
    with zipfile.ZipFile(uit, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zip_uit:
        for relatief in paden:
            zip_uit.write(kaart / relatief, arcname=relatief)


def controleer(cpu_inventaris: dict, kaart_inventaris: dict, deel2: Path,
               paden: list[str], weg: list[str]) -> list[str]:
    """De rem: is deel 1 plus deel 2 exact de kaart-bundel?

    Dit is de controle die de hele splitsing draagt. Klopt er iets niet, dan
    krijgt de gebruiker een app die niet start en dat is precies waar je niet
    achter wilt komen via hem.

    De twee inventarissen worden meegegeven in plaats van opnieuw berekend: op
    de bouwstraat is dat 3,6 GB hashen dat je anders twee keer doet. En de ZIP
    wordt per bestand gelezen en niet in één keer in het geheugen -- dat is 2,8
    GB, en daar valt een kleinere machine op om.
    """
    fouten: list[str] = []

    verwacht = {p: waarde for p, waarde in cpu_inventaris.items()
                if p != MANIFEST_IN_BUNDEL.as_posix()}
    for relatief in paden:
        verwacht[relatief] = kaart_inventaris[relatief]
    for relatief in weg:
        verwacht.pop(relatief, None)

    if set(verwacht) != set(kaart_inventaris):
        te_veel = sorted(set(verwacht) - set(kaart_inventaris))[:4]
        te_weinig = sorted(set(kaart_inventaris) - set(verwacht))[:4]
        fouten.append(f"bestandslijst wijkt af: te veel {te_veel}, te weinig {te_weinig}")
    for relatief, waarde in verwacht.items():
        if kaart_inventaris.get(relatief) != waarde:
            fouten.append(f"inhoud wijkt af: {relatief}")
            if len(fouten) > 8:
                break

    # en de ZIP zelf: staat erin wat het manifest belooft?
    with zipfile.ZipFile(deel2) as zip_deel2:
        namen = {naam.replace("\\", "/") for naam in zip_deel2.namelist()}
        if namen != set(paden):
            fouten.append("deel 2 bevat niet precies de afgesproken bestanden")
        for naam in namen & set(paden):
            som = hashlib.sha256()
            with zip_deel2.open(naam) as lid:
                while True:
                    blok = lid.read(BLOK)
                    if not blok:
                        break
                    som.update(blok)
            if kaart_inventaris.get(naam, (0, ""))[1] != som.hexdigest():
                fouten.append(f"deel 2 heeft andere inhoud voor {naam}")
                break
    return fouten


def maak_manifest(versie: str, basis_url: str, deel2: Path, bij: list[str],
                  kaart_inventaris: dict, weg: list[str]) -> dict:
    """Wat de app in zijn bundel vindt: wat er mist, hoe groot het is, waar het staat.

    De app leest dit zonder internet (zie worker/kaart.py): daarom staan de
    paden, groottes en hashes er per bestand in, en niet alleen een URL.
    """
    return {
        "versie": versie,
        "deel2": {
            "bestand": deel2.name,
            "url": f"{basis_url.rstrip('/')}/{deel2.name}" if basis_url else "",
            "sha256": sha256(deel2),
            "grootte": deel2.stat().st_size,
            "uitgepakt": int(sum(kaart_inventaris[p][0] for p in bij)),
            "bestanden": [
                {"pad": p, "sha256": kaart_inventaris[p][1], "grootte": kaart_inventaris[p][0]}
                for p in bij
            ],
            "weg": weg,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ontleder = argparse.ArgumentParser(description=__doc__,
                                       formatter_class=argparse.RawDescriptionHelpFormatter)
    ontleder.add_argument("cpu", type=Path, help="de processor-bundel")
    ontleder.add_argument("kaart", type=Path, help="de kaart-bundel")
    ontleder.add_argument("uit", type=Path, help="waar de ZIP's en het manifest komen")
    ontleder.add_argument("--basis-url", default="", help="waar deel 2 gedownload wordt")
    ontleder.add_argument("--versie", default="", help="versienummer voor het manifest")
    argumenten = ontleder.parse_args(argv)

    for map_ in (argumenten.cpu, argumenten.kaart):
        if not (map_ / "Stemmenkast.exe").exists():
            print(f"Geen bundel: {map_} (Stemmenkast.exe ontbreekt)", file=sys.stderr)
            return 1
    argumenten.uit.mkdir(parents=True, exist_ok=True)
    # Een oud manifest in de processor-bundel zou de vergelijking vervuilen.
    (argumenten.cpu / MANIFEST_IN_BUNDEL).unlink(missing_ok=True)

    print("Beide bundels lezen en vergelijken…", flush=True)
    cpu_inventaris = inventaris(argumenten.cpu)
    kaart_inventaris = inventaris(argumenten.kaart)
    bij, weg = vergelijk(cpu_inventaris, kaart_inventaris)
    kaart_mb = sum(kaart_inventaris[p][0] for p in bij) / 1e6
    print(f"  processor-bundel : {len(cpu_inventaris):5d} bestanden, "
          f"{sum(w[0] for w in cpu_inventaris.values()) / 1e6:.0f} MB")
    print(f"  kaart-bundel     : {len(kaart_inventaris):5d} bestanden, "
          f"{sum(w[0] for w in kaart_inventaris.values()) / 1e6:.0f} MB")
    print(f"  deel 2 nodig     : {len(bij):5d} bestanden, {kaart_mb:.0f} MB uitgepakt")
    if weg:
        print(f"  weg te halen     : {len(weg):4d} bestanden "
              f"({', '.join(weg[:2])}{' …' if len(weg) > 2 else ''})")

    deel1 = argumenten.uit / "Stemmenkast-Windows.zip"
    deel2 = argumenten.uit / "Stemmenkast-Kaart-Deel2.zip"
    manifest_pad = argumenten.uit / MANIFEST_NAAM

    print("Deel 2 pakken (wat de kaart toevoegt)…", flush=True)
    maak_deel2(argumenten.kaart, bij, deel2)

    # Het manifest gaat de processor-bundel in: de app leest daaruit wat er mist,
    # hoe groot het is en waar het vandaan komt -- zonder internet.
    manifest = maak_manifest(argumenten.versie, argumenten.basis_url, deel2, bij,
                             kaart_inventaris, weg)
    tekst = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    manifest_pad.write_text(tekst, encoding="utf-8")
    in_bundel = argumenten.cpu / MANIFEST_IN_BUNDEL
    in_bundel.parent.mkdir(parents=True, exist_ok=True)
    in_bundel.write_text(tekst, encoding="utf-8")

    print("Deel 1 pakken (de app, met het manifest erin)…", flush=True)
    if maak_zip(argumenten.cpu, deel1, "app") != 0:
        print("Deel 1 kon niet gepakt worden", file=sys.stderr)
        return 1

    print("Controleren of deel 1 plus deel 2 exact de kaart-bundel is…", flush=True)
    fouten = controleer(cpu_inventaris, kaart_inventaris, deel2, bij, weg)
    if fouten:
        for fout in fouten:
            print(f"  FOUT: {fout}", file=sys.stderr)
        return 1

    print()
    print(f"deel 1 (de app)   : {deel1.stat().st_size / 1e6:8.0f} MB  {deel1.name}")
    print(f"deel 2 (de kaart) : {deel2.stat().st_size / 1e6:8.0f} MB  {deel2.name}")
    print(f"manifest          : {manifest_pad.name} ({len(bij)} bestanden)")
    print(f"De gebruiker downloadt {deel1.stat().st_size / 1e6:.0f} MB in plaats van "
          f"{(deel1.stat().st_size + deel2.stat().st_size) / 1e6:.0f} MB.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
