#!/usr/bin/env python3
"""Haalt uit de Windows-bundel wat bewezen niet nodig is.

De GPU-bundel is bijna 2 GB en dat zit vrijwel helemaal in de CUDA-bibliotheken.
Uit de importtabellen van de echte DLL's (na te lezen in de bouwlog) blijkt:

- ``torch_cuda.dll`` eist bij het laden cublas, cublasLt, cudnn, cufft,
  **cusolver**, **cusparse** en nvrtc. Die mogen dus nooit weg -- ontbreekt er
  een, dan laadt de CUDA-kant van torch niet en rekent de app stil op de
  processor.
- ``nvrtc64_*_0.alt.dll`` is de *reserveversie* van nvrtc: alleen nodig als de
  gewone versie niet te laden is. Scheelt 36 MB in de ZIP.
- ``cusolverMg64_*.dll`` is cuSOLVER voor **meerdere kaarten tegelijk**. Niets
  importeert hem: ``cusolver64_12.dll`` doet het niet en ``torch_cuda.dll`` ook
  niet. Scheelt 71 MB.

Wat weg moet wordt op patroon gezocht, zodat een versienummer in de naam niet
uitmaakt. Daarna wordt gecontroleerd dat alles wat torch nodig heeft er nog is:
dat is de rem op een fout die je anders pas bij de gebruiker merkt.

    python scripts/versmal.py dist/Stemmenkast
"""
from __future__ import annotations

import sys
from pathlib import Path

# patronen (bestandsnaam) die weg mogen, met de reden erbij
WEG: list[tuple[str, str]] = [
    ("nvrtc*.alt.dll", "reserveversie van nvrtc"),
    ("cusolverMg*.dll", "cuSOLVER voor meerdere kaarten tegelijk"),
]

# En dit moet er blijven staan: de harde eisen van torch_cuda.dll en torch zelf.
MOET: list[str] = [
    "cublas64_", "cublasLt64_", "cudnn64_9.dll", "cufft64_", "cusolver64_",
    "cusparse64_", "nvrtc64_", "torch_cuda.dll", "torch_cpu.dll",
]


def versmal(bundel: Path) -> int:
    if not bundel.is_dir():
        print(f"Bundel ontbreekt: {bundel}", file=sys.stderr)
        return 1

    alle = [p for p in bundel.rglob("*") if p.is_file()]
    if not alle:
        print(f"Geen bestanden in {bundel}", file=sys.stderr)
        return 1

    totaal_voor = sum(p.stat().st_size for p in alle)
    geraakt: list[tuple[str, int]] = []
    for patroon, reden in WEG:
        for pad in alle:
            if pad.match(patroon):
                grootte = pad.stat().st_size
                pad.unlink()
                geraakt.append((pad.name, grootte))
                print(f"weggelaten: {pad.name} ({grootte / 1048576:.1f} MB) -- {reden}")

    if not geraakt:
        print("Let op: niets weggelaten; staan de CUDA-bibliotheken wel in de bundel?",
              file=sys.stderr)

    # De rem: alles wat torch nodig heeft moet er nog zijn.
    over = [p.name for p in bundel.rglob("*") if p.is_file()]
    ontbreekt = [naam for naam in MOET if not any(o.startswith(naam) for o in over)]
    if ontbreekt:
        print("Dit is nu verdwenen terwijl torch het nodig heeft: "
              + ", ".join(ontbreekt), file=sys.stderr)
        return 1

    totaal_na = sum(p.stat().st_size for p in bundel.rglob("*") if p.is_file())
    print(f"bundel: {totaal_voor / 1048576:.0f} MB -> {totaal_na / 1048576:.0f} MB "
          f"({(totaal_voor - totaal_na) / 1048576:.0f} MB minder)")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(versmal(Path(sys.argv[1])))
