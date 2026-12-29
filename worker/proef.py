#!/usr/bin/env python3
"""Kleine proef: laadt de zware bibliotheken en meldt hun versies als JSON.

Wordt door de Windows-app in een eigen werkerproces gestart
(``Stemmenkast.exe --werk proef.py --out <bestand>``) en is het bewijs dat de
gebundelde torch/demucs/deformer-stack echt werkt -- niet alleen dat het bestand
bestaat. Het resultaat gaat naar ``--out`` (een venster-app heeft geen console,
dus op stdout valt niet te rekenen) en, als het kan, ook naar het scherm.

    python worker/proef.py
    python worker/proef.py --out proef.json --met-model
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Proef de zware bibliotheken.")
    parser.add_argument("--out", type=Path, default=None,
                        help="schrijf de uitslag hier als JSON weg")
    parser.add_argument("--met-model", action="store_true",
                        help="laad ook het Demucs-model (raakt het netwerk)")
    args = parser.parse_args(argv)

    versies: dict[str, str] = {"python": sys.version.split()[0]}
    for naam in ("numpy", "soundfile", "torch", "torchaudio"):
        try:
            module = __import__(naam)
            versies[naam] = str(getattr(module, "__version__", "?"))
        except Exception as fout:  # pragma: no cover - bundelfout
            versies[naam] = f"FOUT: {fout}"

    try:
        import demucs

        versies["demucs"] = str(getattr(demucs, "__version__", "?"))
    except Exception as fout:  # pragma: no cover
        versies["demucs"] = f"FOUT: {fout}"

    try:
        import deformer

        versies["deformer"] = str(getattr(deformer, "__version__", "?"))
    except Exception as fout:  # pragma: no cover
        versies["deformer"] = f"FOUT: {fout}"

    if args.met_model:
        try:
            from demucs.pretrained import get_model

            model = get_model("htdemucs_6s")
            versies["demucs_model"] = ",".join(model.sources)
        except Exception as fout:  # pragma: no cover
            versies["demucs_model"] = f"FOUT: {fout}"

    # Is dit een bouw die een grafische kaart kán gebruiken? Dat is iets anders
    # dan of deze machine er een heeft: op een bouwstraat staat geen kaart, maar
    # aan torch.version.cuda is te zien of de bouw het zou kunnen.
    try:
        import torch

        versies["cuda"] = str(getattr(torch.version, "cuda", "") or "")
        versies["cuda_beschikbaar"] = str(torch.cuda.is_available())
        # Voor welke grafische kaarten deze bouw kernels heeft. Zonder sm_120
        # kan een RTX 50-serie (Blackwell) niet rekenen, ook al is de kaart er.
        versies["arch"] = ",".join(torch.cuda.get_arch_list())
        if torch.cuda.is_available():
            versies["kaart"] = torch.cuda.get_device_name(0)
            # Hoeveel geheugen de kaart heeft is het verschil tussen 'het lukt'
            # en 'het loopt vol': DeFormer vraagt veel, en op een kaart van 8 GB
            # met andere programma's erbij zit het er zomaar tegenaan.
            try:
                _, totaal = torch.cuda.mem_get_info()
                versies["vram_gb"] = round(totaal / 1e9, 1)
            except Exception:
                pass
    except Exception as fout:  # pragma: no cover
        versies["cuda"] = f"FOUT: {fout}"

    from paden import hulpmiddel

    versies["ffmpeg"] = hulpmiddel("ffmpeg") or "NIET GEVONDEN"
    versies["ffprobe"] = hulpmiddel("ffprobe") or "niet aanwezig"

    tekst = json.dumps(versies, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(tekst, encoding="utf-8")
    try:
        if sys.stdout is not None:
            print(tekst, flush=True)
    except Exception:
        pass

    fouten = [k for k, v in versies.items() if isinstance(v, str) and v.startswith("FOUT:")]
    return 1 if fouten else 0


if __name__ == "__main__":
    sys.exit(main())
