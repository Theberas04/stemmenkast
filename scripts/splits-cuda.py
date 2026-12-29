#!/usr/bin/env python3
"""Haalt de CUDA-bibliotheken van NVIDIA uit de Windows-bundel en zet ze apart.

De GPU-versie komt in twee downloads, omdat de app plus de CUDA-bibliotheken
boven de 2 GB uitkomt en GitHub grotere release-assets weigert. Snijden in die
bibliotheken is geen optie: uit de DT_NEEDED-keten van libtorch_cuda blijkt dat
cuDNN, cuBLAS, cuFFT, cuRAND, cuSPARSE, NCCL en NVSHMEM er allemaal in zitten.

Waar PyInstaller ze neerzet verschilt per versie (niet per se onder
``_internal\\nvidia``), dus dit script zoekt ze op naam en onthoudt de plek: wat
het verplaatst komt in dezelfde mapstructuur in de staging-map, zodat uitpakken
in de app-map precies goed landt.

    python scripts/splits-cuda.py dist/Stemmenkast dist/gpu-bib
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

# Begin van de bestandsnaam waaraan een CUDA-bibliotheek van NVIDIA te herkennen
# is. Bewust breed: de namen verschillen per versie (cudnn64_9.dll,
# cublasLt64_12.dll, nvJitLink64_12.dll, nvrtc64_120_0.dll, enzovoort).
BEGIN = (
    "cudnn", "cublas", "cublasLt", "cufft", "curand", "cusparse", "cusparseLt",
    "cusolver", "nccl", "nvjitlink", "nvJitLink", "nvrtc", "cudart", "nvshmem",
    "nvToolsExt", "cufile", "cupti", "nvperf",
)


def is_cuda_dll(pad: Path) -> bool:
    return pad.suffix.lower() == ".dll" and pad.name.startswith(BEGIN)


def splits(app: Path, staging: Path) -> int:
    if not app.is_dir():
        print(f"App-map ontbreekt: {app}", file=sys.stderr)
        return 1
    gevonden = sorted(p for p in app.rglob("*") if p.is_file() and is_cuda_dll(p))
    if not gevonden:
        # Dan is er iets mis met de bouw: zonder deze bibliotheken kan torch de
        # grafische kaart niet gebruiken en valt de app stil terug op de processor.
        print("Geen enkele CUDA-bibliotheek in de bundel gevonden.", file=sys.stderr)
        print("(gezocht op namen die met "
              + ", ".join(BEGIN[:6]) + ", ... beginnen)", file=sys.stderr)
        return 1

    per_map: dict[str, list[int]] = {}
    verplaatst = 0
    totaal = 0
    grootste: list[tuple[int, str]] = []
    for pad in gevonden:
        relatief = pad.relative_to(app)
        doel = staging / relatief
        doel.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(pad), str(doel))
        grootte = doel.stat().st_size
        verplaatst += 1
        totaal += grootte
        per_map.setdefault(relatief.parent.as_posix(), []).append(grootte)
        grootste.append((grootte, relatief.as_posix()))

    print(f"CUDA-bibliotheken apart gezet: {verplaatst} bestanden, "
          f"{totaal / 1048576:.0f} MB")
    print("waar ze stonden (zodat dit niet meer geraden hoeft te worden):")
    for map_, maten in sorted(per_map.items()):
        print(f"  {map_:44s} {len(maten):3d} bestanden {sum(maten) / 1048576:8.1f} MB")
    print("grootste:")
    for grootte, naam in sorted(grootste, reverse=True)[:6]:
        print(f"  {grootte / 1048576:8.1f} MB  {naam}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(splits(Path(sys.argv[1]), Path(sys.argv[2])))
