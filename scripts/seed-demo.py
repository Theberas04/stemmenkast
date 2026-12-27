#!/usr/bin/env python3
"""Demo-inhoud voor Stemmenkast: maakt korte nummers en zet ze via de API klaar.

De clips worden met ffmpeg gesynthetiseerd (geen auteursrecht op de audio) en
door de app zelf gescheiden -- hetzelfde pad als een echte gebruiker volgt.
Zo staan er echte, door de app gemaakte stembanden in de demo.

    python3 scripts/seed-demo.py                     # tegen http://127.0.0.1:8787
    python3 scripts/seed-demo.py http://192.168.1.100
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787").rstrip("/")
MOTOR = os.environ.get("STEMKAST_MOTOR", "demucs")

DEMOS = [
    ("De Kelders", "Nachtdienst", 22,
     "sine=frequency=98:duration=22", "sine=frequency=147:duration=22",
     "sine=frequency=392:duration=22", "sine=frequency=587:duration=22"),
    ("Marlijn Vos", "Zomer op de dijk", 20,
     "sine=frequency=110:duration=20", "sine=frequency=330:duration=20",
     "sine=frequency=659:duration=20", "sine=frequency=988:duration=20"),
    ("Studio Werdens", "Oefenruimte", 18,
     "sine=frequency=82:duration=18", "sine=frequency=196:duration=18",
     "sine=frequency=523:duration=18", "sine=frequency=784:duration=18"),
]


def maak_clip(doel: Path, duur: int, toon1: str, toon2: str, toon3: str, toon4: str) -> None:
    """Bouw een kort stereomixje: bastoon, akkoord, melodie en een ritmische laag."""
    filter_complex = (
        "[0][1][2]amix=inputs=3:normalize=0[muz];"
        "[3]volume=0.25[ruis];"
        "[muz][ruis]amix=inputs=2:normalize=0,volume=0.6,"
        "aecho=0.8:0.7:60|120:0.3|0.2[uit]"
    )
    commando = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", toon1,
        "-f", "lavfi", "-i", toon2,
        "-f", "lavfi", "-i", toon3,
        "-f", "lavfi", "-i", f"anoisesrc=d={duur}:c=pink:a=0.5",
        "-filter_complex", filter_complex, "-map", "[uit]",
        "-ac", "2", "-ar", "44100", str(doel),
    ]
    subprocess.run(commando, check=True)


def multipart(velden: dict[str, str], bestand: tuple[str, bytes, str]) -> tuple[bytes, str]:
    grens = "----stemmenkast" + uuid.uuid4().hex
    buf = io.BytesIO()
    for naam, waarde in velden.items():
        buf.write(f"--{grens}\r\n".encode())
        buf.write(f'Content-Disposition: form-data; name="{naam}"\r\n\r\n'.encode())
        buf.write(waarde.encode("utf-8"))
        buf.write(b"\r\n")
    naam, inhoud, ctype = bestand
    buf.write(f"--{grens}\r\n".encode())
    buf.write(f'Content-Disposition: form-data; name="bestand"; filename="{naam}"\r\n'.encode())
    buf.write(f"Content-Type: {ctype}\r\n\r\n".encode())
    buf.write(inhoud)
    buf.write(f"\r\n--{grens}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={grens}"


def post_job(velden: dict[str, str], naam: str, inhoud: bytes) -> dict:
    ctype = mimetypes.guess_type(naam)[0] or "audio/wav"
    body, ct = multipart(velden, (naam, inhoud, ctype))
    verzoek = urllib.request.Request(f"{BASE}/api/jobs", data=body, method="POST")
    verzoek.add_header("Content-Type", ct)
    verzoek.add_header("X-Stemmenkast", "1")
    with urllib.request.urlopen(verzoek, timeout=300) as antwoord:
        return json.loads(antwoord.read().decode("utf-8"))


def wacht_klaar(job_id: int, max_seconden: int = 1800) -> dict:
    begin = time.time()
    laatste = ""
    while time.time() - begin < max_seconden:
        with urllib.request.urlopen(f"{BASE}/api/jobs/{job_id}", timeout=30) as antwoord:
            job = json.loads(antwoord.read().decode("utf-8"))["job"]
        regel = f"  {job['titel']}: {job['status']} {job['procent']}% -- {job['melding']}"
        if regel != laatste:
            print(regel, flush=True)
            laatste = regel
        if job["status"] in ("klaar", "fout"):
            return job
        time.sleep(3)
    raise TimeoutError(f"job {job_id} niet klaar binnen {max_seconden}s")


def main() -> int:
    try:
        with urllib.request.urlopen(f"{BASE}/api/stems", timeout=15) as antwoord:
            info = json.loads(antwoord.read().decode("utf-8"))
    except urllib.error.URLError as fout:
        print(f"Kon {BASE} niet bereiken: {fout}", file=sys.stderr)
        return 2
    print(f"Verbonden met Stemmenkast v{info.get('versie')} op {BASE}")

    werkmap = Path(tempfile.mkdtemp(prefix="stemmenkast-demo-"))
    for artiest, titel, duur, t1, t2, t3, t4 in DEMOS:
        pad = werkmap / f"{artiest} - {titel}.wav"
        print(f"Clip maken: {artiest} - {titel} ({duur}s)")
        maak_clip(pad, duur, t1, t2, t3, t4)
        data = post_job({"titel": titel, "artiest": artiest, "bestandsnaam": pad.name,
                         "motor": MOTOR},
                        pad.name, pad.read_bytes())
        job = data.get("job") or {}
        print(f"Toegevoegd als job {job.get('id')}")
        klaar = wacht_klaar(int(job["id"]))
        if klaar["status"] != "klaar":
            print(f"  mislukt: {klaar.get('fout')}", file=sys.stderr)
        else:
            print(f"  klaar met {len(klaar.get('stems', []))} stembanden")
    print("Demo-inhoud klaar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
