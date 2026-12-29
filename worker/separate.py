#!/usr/bin/env python3
"""Achtergrondwerker van Stemmenkast: splitst één nummer in stembanden.

Draait in de .venv van het project (daar zitten torch, demucs en deformer in) en
wordt als los proces gestart door server.py, zodat de webserver zelf geen zware
bibliotheken hoeft te importeren.

    python worker/separate.py --engine demucs   --input nummer.mp3 --outdir <map>
    python worker/separate.py --engine deformer --input nummer.mp3 --outdir <map> \
        --ckpt models/deformer_s.pt

Schrijft per stemband een .flac in <map>/stems/ en een mp3-preview in
<map>/stems_mp3/, plus <map>/status.json met de voortgang.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# Fragmentatie was een van de oorzaken van 'kan 2,6 GB niet vrijmaken terwijl er
# 0 vrij is': torch houdt geheugenblokken vast en vindt dan geen aaneengesloten
# stuk meer, ook al is er samen genoeg. Deze stand laat blokken groeien in plaats
# van ze te versnipperen. Moet vóór de eerste torch-import staan.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engines  # noqa: E402
import paden  # noqa: E402


def schrijf_status(pad: Path, **velden) -> None:
    """Schrijf de voortgang atomair weg (de server leest dit bestand)."""
    tijdelijk = pad.with_suffix(".tmp")
    try:
        tijdelijk.write_text(json.dumps({"bijgewerkt": time.time(), **velden}), encoding="utf-8")
        os.replace(tijdelijk, pad)
    except OSError:
        pass


def lees_duur_seconden(pad: Path) -> float:
    """Duur van het audiobestand via soundfile; 0.0 als het niet lukt."""
    try:
        import soundfile as sf

        info = sf.info(str(pad))
        if info.frames and info.samplerate:
            return float(info.frames) / float(info.samplerate)
    except Exception:
        pass
    return 0.0


def _maak_preview(bron: Path, doel: Path) -> None:
    """Kleine MP3-versie van een stemband voor de speler in de browser."""
    ffmpeg = paden.hulpmiddel("ffmpeg")
    if not ffmpeg:
        return
    try:
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(bron),
             "-ac", "2", "-b:a", "192k", str(doel)],
            capture_output=True, timeout=900,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _schrijf_stems(outdir: Path, samplerate: int, signalen: dict) -> list[dict]:
    """Schrijf elke stemband als FLAC plus MP3-preview en geef de lijst terug.

    FLAC is verliesvrij en stille banden comprimeren bijna weg; de MP3 is voor de
    speler in de browser, want een volledig gedecodeerde Float32-buffer per
    stemband zou honderden MB's browsergeheugen kosten.
    """
    import soundfile as sf

    stems_map = outdir / "stems"
    mp3_map = outdir / "stems_mp3"
    stems_map.mkdir(parents=True, exist_ok=True)
    mp3_map.mkdir(parents=True, exist_ok=True)
    uitvoer: list[dict] = []
    for slot, signaal in signalen.items():
        if signaal is None:
            continue
        array = signaal.detach().cpu().numpy() if hasattr(signaal, "detach") else signaal
        if array.ndim == 2 and array.shape[0] < array.shape[1]:
            array = array.T  # [kanalen, tijd] -> [tijd, kanalen]
        doel = stems_map / f"{slot}.flac"
        sf.write(str(doel), array, samplerate, subtype="PCM_16", format="FLAC")
        _maak_preview(doel, mp3_map / f"{slot}.mp3")
        uitvoer.append({
            "slot": slot,
            "naam": engines.naam_van_slot(_HUIDIGE_MOTOR, slot),
            "bestand": f"{slot}.flac",
            "grootte": doel.stat().st_size,
        })
    # Zang vooraan, zodat kanaal 1 van elke bundel de zang is.
    return engines.op_volgorde(uitvoer)


def duur_tekst(seconden: float) -> str:
    """Leesbare resteertijd: '8 uur 35 min', '12 min', '45 sec'.

    Niet '514:39' -- dat leest niemand, en het is precies het getal waar iemand
    naar staat te kijken als hij wil weten of hij nog moet wachten of niet.
    """
    seconden = max(0, int(seconden))
    if seconden < 45:
        return f"{seconden} sec"
    minuten = int(round(seconden / 60))
    if minuten < 60:
        return f"{minuten} min"
    uren, minuten = divmod(minuten, 60)
    if minuten == 0:
        return f"{uren} uur"
    return f"{uren} uur {minuten} min"


def segment_klaar(d: dict) -> bool:
    """Is dit het einde van een segment?

    Demucs meldt elk segment twee keer: bij 'start' en bij 'end'. Alleen 'end'
    betekent dat er echt een stuk klaar is. Eerder stond hier een gewone
    waarheidstest op 'state', en omdat 'end' ook waar is viel álles weg: de balk
    bleef op 2% staan tot het wegschrijven begon.
    """
    return d.get("state") == "end"


def segment_seconden(model) -> float:
    """Hoe lang één segment is, in seconden.

    htdemucs_6s is een zak met modellen (BagOfModels); die heeft zelf geen
    'segment', de modellen erin wel. Zonder deze omweg klapt de voortgang eruit
    met "'BagOfModels' object has no attribute 'segment'".
    """
    for kandidaat in [model] + list(getattr(model, "models", []) or []):
        waarde = getattr(kandidaat, "segment", None)
        if waarde:
            return float(waarde)
    return 7.8  # de standaardsegmenteerlengte van Demucs


def kies_apparaat(gevraagd: str = "auto") -> str:
    """De grafische kaart als het kan, anders de processor.

    De Windows-app wordt met de processorversie van torch gebouwd, dus daar komt
    er 'cpu' uit; met een cuda-build pakt hij de kaart vanzelf. Met
    STEMKAST_APPARAAT of --device forceer je er een.
    """
    # Een expliciete keuze wordt niet ter discussie gesteld -- ook niet als torch
    # ontbreekt. Pas als het 'auto' is, gaan we kijken wat deze machine kan.
    keuze = (gevraagd or "").strip().lower()
    if keuze in ("", "auto"):
        keuze = (os.environ.get("STEMKAST_APPARAAT") or "auto").strip().lower()
    if keuze not in ("", "auto"):
        return keuze

    try:
        import torch
    except Exception:  # pragma: no cover - kale installatie zonder torch
        return "cpu"

    try:
        if torch.cuda.is_available():
            return "cuda"
        achterkant = getattr(torch.backends, "mps", None)
        if achterkant is not None and achterkant.is_available():
            return "mps"
    except Exception:  # pragma: no cover - bouw zonder ondersteuning
        pass
    return "cpu"


def apparaat_naam(apparaat: str) -> str:
    """Hoe je het apparaat in een zin noemt."""
    return {"cuda": "de grafische kaart (cuda)", "mps": "de grafische kaart (mps)",
            "cpu": "de processor"}.get(apparaat, apparaat)


def kaart_geheugen() -> tuple[int, int]:
    """(vrij, totaal) in bytes van de grafische kaart; (0, 0) als er geen is."""
    try:
        import torch

        if torch.cuda.is_available():
            vrij, totaal = torch.cuda.mem_get_info()
            return int(vrij), int(totaal)
    except Exception:
        pass
    return 0, 0


def leeg_kaart() -> None:
    """Geef het kaartgeheugen terug dat torch nog vasthoudt."""
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:
        pass


def is_vol_geheugen(tekst: str) -> bool:
    """Zegt deze melding dat het kaartgeheugen vol zat?

    torch zegt het op verschillende manieren, en juist de waarschuwende variant
    ('memory allocation failed with OOM on device 0') noemt het woord cuda niet.
    """
    laag = (tekst or "").lower()
    return any(stuk in laag for stuk in (
        "out of memory",
        "outofmemory",
        "out_of_memory",
        "memory allocation failed",
        "oom on device",
    )) or ("cuda" in laag and "memory" in laag and "alloc" in laag)


def kies_segment(apparaat: str, totaal_bytes: int | None = None) -> float | None:
    """Kleiner stuk per keer als de grafische kaart weinig geheugen heeft.

    Demucs verwerkt een nummer in stukken; hoe groter zo'n stuk, hoe meer
    geheugen er in één keer nodig is. Op een kaart van 8 GB is dat het verschil
    tussen wel en niet passen -- Tom kreeg 'memory allocation failed with OOM'
    op een RTX 5070 met 8 GB. Het resultaat verandert er nauwelijks van: Demucs
    plakt de stukken met overlap aan elkaar.

    Geeft None terug als de standaard goed is (of als er geen kaart is).
    """
    if apparaat != "cuda":
        return None
    if totaal_bytes is None:
        _, totaal_bytes = kaart_geheugen()
    if not totaal_bytes:
        return None
    gb = totaal_bytes / 1e9
    if gb >= 16:
        return None          # ruim genoeg: laat Demucs zijn eigen maat kiezen
    if gb >= 12:
        return 6.0
    if gb >= 8:
        return 4.0
    return 3.0


def geheugen_tekst() -> str:
    """Korte regel over het kaartgeheugen, voor in de voortgang."""
    vrij, totaal = kaart_geheugen()
    if not totaal:
        return ""
    return f"{vrij / 1e9:.1f} van {totaal / 1e9:.1f} GB vrij"


_HUIDIGE_MOTOR = engines.STANDAARD_MOTOR


# ---------------------------------------------------------------------------
# Demucs -- licht, zes stembanden
# ---------------------------------------------------------------------------
def scheid_demucs(args, status_pad: Path, duur: float) -> int:
    import soundfile as sf
    import torch

    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    modelnaam = engines.motor("demucs")["model"]
    segment = kies_segment(args.device)
    schrijf_status(status_pad, fase="laden", procent=2, duur=duur, apparaat=args.device,
                   melding=f"Model {modelnaam} laden op {apparaat_naam(args.device)}…"
                           + (f" (stukken van {segment:g} sec)" if segment else ""))
    model = get_model(modelnaam)
    model.eval()
    sr_model = int(model.samplerate)

    audio, sr = sf.read(str(args.input), dtype="float32", always_2d=True)  # [tijd, kanalen]
    golf = torch.from_numpy(audio.T)  # [kanalen, tijd]
    if golf.shape[0] == 1:
        golf = golf.repeat(2, 1)
    elif golf.shape[0] > 2:
        golf = golf[:2]
    if sr != sr_model:
        import torchaudio

        golf = torchaudio.functional.resample(golf, sr, sr_model)

    referentie = golf.mean(0)
    golf = (golf - referentie.mean()) / (referentie.std() + 1e-8)

    totaal = int(golf.shape[-1])
    # De voortgang rekent met de stuklengte die we écht gebruiken: hebben we die
    # verkleind voor het kaartgeheugen, dan is 7,8 s niet meer de maat en zou de
    # schatting te vroeg op 92% staan.
    seg_seconden = float(segment) if segment else segment_seconden(model)
    laatste = {"procent": 4}

    def voortgang(d: dict) -> None:
        if not segment_klaar(d):
            return
        einde = int(d.get("segment_offset", 0)) + int(seg_seconden * sr_model)
        deel = min(1.0, einde / max(totaal, 1))
        procent = max(4, min(92, int(4 + 88 * deel)))
        if procent <= laatste["procent"]:
            return
        laatste["procent"] = procent
        verstreken = time.time() - t0
        eta = int(verstreken * (1 - deel) / deel) if deel > 0 and verstreken > 2 else 0
        rest = f" · nog ± {duur_tekst(eta)}" if eta > 0 else ""
        schrijf_status(status_pad, fase="scheiden", procent=procent, duur=duur, eta=eta,
                       melding=f"Scheiden… {procent}%{rest}")

    t0 = time.time()
    with torch.no_grad():
        schatting = apply_model(
            model, golf[None], device=args.device, shifts=0, split=True,
            overlap=args.overlap, progress=False, callback=voortgang,
            callback_arg={"totaal": totaal},
            # Kleiner stuk per keer als de kaart weinig geheugen heeft; zie
            # kies_segment(). Demucs plakt de stukken met overlap weer aan elkaar.
            segment=segment if args.device == "cuda" else None,
        )[0]
    schatting = schatting * referentie.std() + referentie.mean()

    schrijf_status(status_pad, fase="schrijven", procent=94, duur=duur,
                   melding="Stembanden wegschrijven…")
    signalen = {naam: schatting[i] for i, naam in enumerate(model.sources)}
    uitvoer = _schrijf_stems(args.outdir, sr_model, signalen)
    schrijf_status(status_pad, fase="klaar", procent=100, duur=duur, melding="Klaar",
                   seconden=round(time.time() - t0, 1), stems=uitvoer, samplerate=sr_model,
                   apparaat=args.device)
    return 0


# ---------------------------------------------------------------------------
# DeFormer -- zwaar, twaalf stembanden
# ---------------------------------------------------------------------------
def scheid_deformer(args, status_pad: Path, duur: float) -> int:
    try:
        import zuinig

        # Stukgewijze aandacht/fusie houdt de geheugenpiek lager; zie worker/zuinig.py.
        # Alleen op de processor: op een grafische kaart is het alleen maar
        # langzamer, en daar is het geheugen het probleem niet.
        if args.device == "cpu":
            zuinig.activeer(batch=int(os.environ.get("STEMKAST_ZUINIG", "4")))

        from deformer import Separator, load_model, read_audio
    except Exception as fout:  # pragma: no cover - installatieprobleem
        schrijf_status(status_pad, fase="fout", procent=0,
                       melding=f"Kon DeFormer niet laden: {fout}")
        return 2

    if not Path(args.ckpt).exists():
        # In de Windows-app is het checkpoint niet meegebundeld; haal het zelf op.
        import modellen

        ckpt_pad = Path(args.ckpt)
        schrijf_status(status_pad, fase="laden", procent=2, duur=duur,
                       melding=f"{ckpt_pad.name} ophalen…")

        def voortgang(procent: int, tekst: str) -> None:
            schrijf_status(status_pad, fase="laden", procent=min(4, max(2, procent // 25)),
                           duur=duur, melding=tekst)

        try:
            ckpt_pad = modellen.zorg_voor_checkpoint(ckpt_pad, ckpt_pad.name, voortgang)
        except Exception as fout:
            schrijf_status(status_pad, fase="fout", procent=0,
                           melding=f"Checkpoint ontbreekt en ophalen lukte niet: {fout}")
            return 2
        args.ckpt = ckpt_pad

    t0 = time.time()
    model = load_model(str(args.ckpt), device=args.device)
    separator = Separator(model, overlap=args.overlap, batch_size=args.batch_size)
    audio, samplerate = read_audio(args.input)

    # Vensters tellen en de forward-pass omwikkelen zodat we onderweg voortgang
    # kunnen wegschrijven -- het model zelf kent geen terugkoppeling.
    seg = int(separator.cfg.segment_samples)
    hop = max(1, int(round(seg * (1 - separator.overlap))))
    lengte = int(audio.shape[-1])
    n_vensters = max(1, len(range(0, max(lengte - seg, 0) + 1, hop)) + (1 if lengte > seg else 0))
    teller = {"klaar": 0}
    originele_forward = model.forward

    def met_voortgang(chunks):  # type: ignore[no-untyped-def]
        uit = originele_forward(chunks)
        teller["klaar"] += 1
        procent = min(90, int(5 + 85 * teller["klaar"] / max(n_vensters, 1)))
        eta = 0
        if teller["klaar"] >= 1:
            per_venster = (time.time() - t0) / teller["klaar"]
            eta = int(per_venster * max(n_vensters - teller["klaar"], 0))
        rest = f" · nog ± {duur_tekst(eta)}" if eta > 0 else ""
        schrijf_status(status_pad, fase="scheiden", procent=procent, duur=duur,
                       vensters=n_vensters, klaar=teller["klaar"], eta=eta,
                       apparaat=args.device,
                       melding=f"Scheiden… {procent}%{rest}")
        return uit

    model.forward = met_voortgang  # type: ignore[assignment]
    try:
        resultaat = separator.separate(audio, samplerate)
    except Exception as fout:  # pragma: no cover - runtimeprobleem
        schrijf_status(status_pad, fase="fout", procent=0,
                       melding=f"Scheiden mislukt: {fout}")
        return 3
    finally:
        model.forward = originele_forward  # type: ignore[assignment]

    schrijf_status(status_pad, fase="schrijven", procent=94, duur=duur,
                   melding="Stembanden wegschrijven…")
    uitvoer = _schrijf_stems(
        args.outdir, samplerate,
        {s["slot"]: resultaat[s["slot"]] for s in engines.stembanden("deformer")
         if s["slot"] in resultaat})
    schrijf_status(status_pad, fase="klaar", procent=100, duur=duur, melding="Klaar",
                   seconden=round(time.time() - t0, 1), stems=uitvoer, samplerate=samplerate,
                   apparaat=args.device)
    return 0


def main(argv: list[str] | None = None) -> int:
    global _HUIDIGE_MOTOR
    parser = argparse.ArgumentParser(description="Een nummer in stembanden scheiden.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--outdir", required=True, type=Path)
    parser.add_argument("--ckpt", default="", help="alleen nodig voor deformer")
    parser.add_argument("--engine", default=engines.STANDAARD_MOTOR)
    parser.add_argument("--overlap", type=float, default=0.25)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--device", default="auto",
                        help="auto, cpu, cuda of mps (standaard: auto)")
    args = parser.parse_args(argv)

    _HUIDIGE_MOTOR = engines.motor(args.engine)["id"]
    args.outdir.mkdir(parents=True, exist_ok=True)
    status_pad = args.outdir / "status.json"
    # Zonder deze controle klapt een leeg of ontbrekend invoerpad pas diep in
    # soundfile, met "Error opening '': System error." als enige uitleg.
    if not str(args.input or "").strip() or not Path(args.input).is_file():
        schrijf_status(status_pad, fase="fout", procent=0,
                       melding=f"Geen invoerbestand: {args.input or '(leeg)'}")
        return 2
    duur = lees_duur_seconden(args.input)
    # Welk apparaat we gebruiken: de grafische kaart als die er is en torch hem
    # kan gebruiken, anders de processor. Zie kies_apparaat().
    args.device = kies_apparaat(args.device)
    geheugen = geheugen_tekst()
    schrijf_status(status_pad, fase="laden", procent=1, duur=duur, apparaat=args.device,
                   melding=f"Starten op {apparaat_naam(args.device)}…"
                           + (f" ({geheugen})" if geheugen else ""))

    functie = scheid_demucs if _HUIDIGE_MOTOR == "demucs" else scheid_deformer
    code = functie(args, status_pad, duur)

    # Zat de kaart vol? Dan is het nummer niet mislukt: hetzelfde werk kan op de
    # processor, alleen langzamer. Een traag antwoord is beter dan een fout -- en
    # op een kaart van 8 GB met andere programma's erbij gebeurt dit makkelijk.
    if code != 0 and args.device == "cuda":
        melding = ""
        try:
            melding = str(json.loads(status_pad.read_text(encoding="utf-8")).get("melding", ""))
        except (OSError, ValueError):
            pass
        if is_vol_geheugen(melding):
            leeg_kaart()
            args.device = "cpu"
            schrijf_status(status_pad, fase="laden", procent=1, duur=duur, apparaat="cpu",
                           melding="De grafische kaart zat vol; ik doe hetzelfde werk op de "
                                   "processor. Dat duurt langer, maar het nummer mislukt niet.")
            return functie(args, status_pad, duur)
    return code


if __name__ == "__main__":
    sys.exit(main())
