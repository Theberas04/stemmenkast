#!/usr/bin/env python3
"""Stemmenkast -- self-hosted 12-stem muziekscheider.

Eén proces, alleen de standaardbibliotheek voor de webserver. Het zware werk
(torch + DeFormer) gebeurt in een los worker-proces dat de server start; zie
worker/separate.py.

Draaien:
    python3 server.py                 # standaard op poort 8787
    PORT=80 python3 server.py

Instellingen via omgevingsvariabelen:
    PORT             poort (standaard 8787)
    HOST             bindadres (standaard 0.0.0.0)
    DATA_DIR         map met nummers + database (standaard ./media)
    STEMKAST_CKPT    pad naar het DeFormer-checkpoint
    STEMKAST_PY      python voor de werkers (standaard ./.venv/bin/python);
                     in de Windows-app niet nodig -- daar start de app zelf
    STEMKAST_WACHTWOORD  wachtwoord voor toevoegen/verwijderen (leeg = open)
    MAX_UPLOAD_MB    maximale uploadgrootte (standaard 200)
"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import http.cookies
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
import paden  # noqa: E402

# Waar de programmabestanden staan: de projectmap, of de bundel van de
# Windows-app. De gegevens (nummers, database, modellen) staan apart, zie
# paden.data_map().
BASIS = paden.basis_map()
PUBLIC = BASIS / "public"

sys.path.insert(0, str(BASIS / "worker"))
import engines  # noqa: E402
import kaart  # noqa: E402

VERSIE = "1.9.0"

SLOTS: list[dict[str, str]] = engines.stembanden(engines.STANDAARD_MOTOR)
SLOT_NAMEN = {s["slot"] for s in SLOTS}
MOTOR_IDS = {m["id"] for m in engines.MOTOREN}
AUDIO_EXT = {".wav", ".flac", ".ogg", ".oga", ".mp3", ".m4a", ".aac", ".opus", ".aiff", ".aif", ".wma"}
CONVERTEER_EXT = {".mp3", ".m4a", ".aac", ".opus", ".wma", ".aiff", ".aif"}

DATA_DIR = Path(os.environ.get("DATA_DIR", paden.data_map() / "media")).resolve()
DB_PAD = DATA_DIR / "stemmenkast.db"
NUMMERS = DATA_DIR / "nummers"
CKPT = Path(os.environ.get("STEMKAST_CKPT",
                           paden.data_map() / "models" / "deformer_s.pt")).resolve()
# Welke python een werker start staat in paden.werker_commando(): los draaien
# is dat de python van de virtuele omgeving (STEMKAST_PY), in de Windows-bundel
# start de app zichzelf opnieuw met --werk.
WACHTWOORD = os.environ.get("STEMKAST_WACHTWOORD", "").strip()
MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024
SESSIE_DAGEN = 120
STANDAARD_POORT = 8787


# ---------------------------------------------------------------------------
# Opslaglaag
# ---------------------------------------------------------------------------
class Opslag:
    """SQLite met één gedeelde verbinding achter een RLock."""

    def __init__(self, pad: Path) -> None:
        pad.parent.mkdir(parents=True, exist_ok=True)
        self._slot = threading.RLock()
        self.db = sqlite3.connect(str(pad), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self._maak_tabellen()

    def _maak_tabellen(self) -> None:
        with self._slot:
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    titel TEXT NOT NULL DEFAULT '',
                    artiest TEXT NOT NULL DEFAULT '',
                    motor TEXT NOT NULL DEFAULT 'demucs',
                    bestand TEXT NOT NULL,
                    origineel TEXT NOT NULL DEFAULT '',
                    duur REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'wacht',
                    procent INTEGER NOT NULL DEFAULT 0,
                    melding TEXT NOT NULL DEFAULT 'In de wachtrij',
                    eta REAL NOT NULL DEFAULT 0,
                    apparaat TEXT NOT NULL DEFAULT '',
                    stems TEXT NOT NULL DEFAULT '[]',
                    fout TEXT NOT NULL DEFAULT '',
                    seconden REAL NOT NULL DEFAULT 0,
                    aangemaakt TEXT NOT NULL,
                    voltooid TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS sessies (
                    sleutel TEXT PRIMARY KEY,
                    vervalt TEXT NOT NULL
                );
                """
            )
            self._kolom_erbij("jobs", "motor", "TEXT NOT NULL DEFAULT 'demucs'")
            self._kolom_erbij("jobs", "eta", "REAL NOT NULL DEFAULT 0")
            self._kolom_erbij("jobs", "apparaat", "TEXT NOT NULL DEFAULT ''")
            self.db.commit()

    def _kolom_erbij(self, tabel: str, kolom: str, soort: str) -> None:
        """Een kolom toevoegen als die nog niet bestaat (installaties van een oudere versie)."""
        bestaand = {rij["name"] for rij in self.db.execute(f"PRAGMA table_info({tabel})")}
        if kolom not in bestaand:
            self.db.execute(f"ALTER TABLE {tabel} ADD COLUMN {kolom} {soort}")

    def voeg_toe(self, titel: str, artiest: str, bestand: str, origineel: str,
                 motor: str | None = None, status: str = "nieuw",
                 melding: str = "Inlezen…") -> int:
        """Nieuwe opdracht, standaard met status 'nieuw'.

        De werker pikt alleen 'wacht' op. Een opdracht wordt aangemaakt voordat
        het audiobestand is omgezet, en toen die tussenstand als 'wacht' in de
        database stond, begon de werker meteen aan een leeg invoerpad en klapte
        hij met "soundfile.LibsndfileError: Error opening '': System error."
        """
        with self._slot:
            cur = self.db.execute(
                "INSERT INTO jobs (titel, artiest, bestand, origineel, motor, status, "
                "melding, aangemaakt) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (titel, artiest, bestand, origineel, motor or engines.STANDAARD_MOTOR,
                 status, melding, nu()),
            )
            self.db.commit()
            nieuwe = cur.lastrowid
        return self.haal(nieuwe)["id"]

    def haal(self, job_id: int) -> dict | None:
        with self._slot:
            rij = self.db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._naar_dict(rij) if rij else None

    def lijst(self) -> list[dict]:
        with self._slot:
            rijen = self.db.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        return [self._naar_dict(r) for r in rijen]

    def werk_bij(self, job_id: int, **velden) -> None:
        if not velden:
            return
        kolommen = ", ".join(f"{k} = ?" for k in velden)
        with self._slot:
            self.db.execute(f"UPDATE jobs SET {kolommen} WHERE id = ?", (*velden.values(), job_id))
            self.db.commit()

    def verwijder(self, job_id: int) -> None:
        with self._slot:
            self.db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            self.db.commit()

    def maak_sessie(self) -> str:
        sleutel = secrets.token_urlsafe(32)
        with self._slot:
            self.db.execute(
                "INSERT INTO sessies (sleutel, vervalt) VALUES (?, ?)",
                (sleutel, tijd_plus_dagen(SESSIE_DAGEN)),
            )
            self.db.commit()
        return sleutel

    def sessie_geldig(self, sleutel: str | None) -> bool:
        if not sleutel:
            return False
        with self._slot:
            rij = self.db.execute(
                "SELECT vervalt FROM sessies WHERE sleutel = ?", (sleutel,)
            ).fetchone()
        return bool(rij and rij["vervalt"] > nu())

    def eindig_sessie(self, sleutel: str | None) -> None:
        if not sleutel:
            return
        with self._slot:
            self.db.execute("DELETE FROM sessies WHERE sleutel = ?", (sleutel,))
            self.db.commit()

    @staticmethod
    def _naar_dict(rij: sqlite3.Row) -> dict:
        d = dict(rij)
        try:
            d["stems"] = engines.op_volgorde(json.loads(d.get("stems") or "[]"))
        except (TypeError, ValueError):
            d["stems"] = []
        return d


OPSLAG: Opslag


# ---------------------------------------------------------------------------
# Hulpfuncties
# ---------------------------------------------------------------------------
BUNDEL_SLOT = threading.Lock()
BUNDEL_BEZIG: set[int] = set()

# De bundels worden meteen na het scheiden alvast gemaakt, zodat de download
# meteen begint in plaats van pas na het bouwen. Dat kost schijfruimte per
# nummer, dus we gooien de oudste bundels weg als het te veel wordt; die worden
# bij een volgend verzoek gewoon opnieuw gemaakt.
BUNDEL_VOORAF = os.environ.get("STEMKAST_BUNDEL_VOORAF", "1").strip().lower() not in (
    "0", "nee", "false", "uit")
BUNDEL_CACHE_MB = int(os.environ.get("STEMKAST_BUNDEL_CACHE_MB", "2500"))


def bundel_pad(job_id: int, modus: str) -> Path:
    """Waar de bundel van deze opdracht hoort te staan."""
    map_ = NUMMERS / str(job_id)
    if modus == "meerkanaals":
        return map_ / "stembanden-meerkanaals.wav"
    if modus == "tracks":
        return map_ / "stembanden-tracks.mka"
    return Path(str(map_ / "stembanden-meerkanaals.wav") + ".kanalen.txt")


def bouw_bundel(job_id: int, modus: str) -> tuple[bool, str]:
    """Maak één bundel met worker/bundel.py. Geeft (gelukt, melding)."""
    echte_modus = "meerkanaals" if modus in ("meerkanaals", "kanalen") else "tracks"
    doel = bundel_pad(job_id, echte_modus)
    if doel.exists():
        return True, ""
    with BUNDEL_SLOT:
        if job_id in BUNDEL_BEZIG:
            return False, "Deze bundel wordt al gemaakt; probeer het zo nog eens."
        BUNDEL_BEZIG.add(job_id)
    try:
        commando = paden.werker_commando("bundel.py", [
            "--jobmap", str(NUMMERS / str(job_id)), "--modus", echte_modus,
            "--uit", str(doel)])
        uitgang = subprocess.run(commando, cwd=str(HIER), capture_output=True,
                                 text=True, timeout=1800)
        if uitgang.returncode != 0 or not doel.exists():
            staart = (uitgang.stderr or uitgang.stdout or "").strip().splitlines()
            return False, staart[-1] if staart else "onbekende fout"
        return True, ""
    except subprocess.TimeoutExpired:
        return False, "Het maken van de bundel duurde te lang."
    except OSError as fout:
        return False, str(fout)
    finally:
        with BUNDEL_SLOT:
            BUNDEL_BEZIG.discard(job_id)


def ruim_bundels_op() -> int:
    """Gooi de oudste bundels weg als het samen te veel schijf wordt. Geeft MB terug."""
    if BUNDEL_CACHE_MB <= 0:
        return 0
    try:
        bundels = sorted((p for p in NUMMERS.glob("*/stembanden-*") if p.is_file()),
                         key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return 0
    grens = BUNDEL_CACHE_MB * 1024 * 1024
    totaal = 0
    weg = 0
    for pad in bundels:
        try:
            grootte = pad.stat().st_size
        except OSError:
            continue
        totaal += grootte
        if totaal <= grens:
            continue
        try:
            pad.unlink()
            weg += grootte
            if pad.suffix == ".wav":
                Path(str(pad) + ".kanalen.txt").unlink(missing_ok=True)
        except OSError:
            continue
    return weg // (1024 * 1024)


def bouw_bundels_vooraf(job_id: int) -> None:
    """Bouw de bundels meteen na het scheiden, zodat de download meteen klaar is."""
    for modus in ("meerkanaals", "tracks"):
        gelukt, melding = bouw_bundel(job_id, modus)
        if not gelukt:
            if melding:
                sys.stderr.write(f"[stemmenkast] bundel {modus} van {job_id}: {melding}\n")
            return  # de andere ook niet; bij een volgend verzoek gebeurt het alsnog
    weg = ruim_bundels_op()
    if weg:
        sys.stderr.write(f"[stemmenkast] {weg} MB oude bundels opgeruimd\n")


def nu() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def tijd_plus_dagen(dagen: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + dagen * 86400))


def veilige_naam(tekst: str, max_lengte: int = 60) -> str:
    tekst = unicodedata.normalize("NFKD", tekst or "").encode("ascii", "ignore").decode()
    tekst = re.sub(r"[^A-Za-z0-9._ -]+", "", tekst).strip().replace(" ", "_")
    return tekst[:max_lengte] or "naamloos"


def splits_titel(bestandsnaam: str) -> tuple[str, str]:
    """'Artiest - Titel.mp3' -> (artiest, titel). Anders titel = bestandsnaam."""
    stam = Path(bestandsnaam).stem
    for scheiding in (" - ", " – ", " — "):
        if scheiding in stam:
            links, rechts = stam.split(scheiding, 1)
            links, rechts = links.strip(), rechts.strip()
            if links and rechts:
                return links, rechts
    return "", stam.strip() or "Naamloos"


def lees_mij_tekst(job: dict) -> str:
    """Begeleidend briefje in de zip: waar komt dit vandaan en wat zit waar."""
    motor = engines.motor(job.get("motor"))
    stembanden = engines.op_volgorde(list(job.get("stems") or []))
    regels = [
        "Stemmenkast -- stembanden",
        "=" * 40,
        "",
        f"Titel:   {job.get('titel') or 'Naamloos'}",
        f"Artiest: {job.get('artiest') or 'onbekend'}",
        f"Motor:   {motor['naam']} ({motor['licentie']})",
        "",
        "In deze map staat elke stemband als los FLAC-bestand.",
        "",
        "Ook als meerkanaals bestand op te halen (elke stemband een eigen",
        "kanaal of track) via de knop in het mengpaneel. De zang zit altijd",
        "op kanaal 1:",
        "",
        "  * meerkanaals WAV -- 16-bits PCM, een kanaal per stemband,",
        "    in deze volgorde:",
        "",
    ]
    for i, stem in enumerate(stembanden, start=1):
        regels.append(f"    {i}. {stem.get('naam', stem.get('slot'))}")
    regels += [
        "",
        "  * losse tracks (Matroska, .mka) -- een benoemde audiotrack per",
        "    stemband; in VLC of mpv kies je per track wat je hoort.",
        "",
        "De app bevat geen code of gewichten van derden; zie ATTRIBUTION.md",
        "in de repository voor de licenties van de gebruikte modellen.",
        "",
    ]
    return "\n".join(regels)


def parse_multipart(body: bytes, content_type: str) -> dict[str, bytes]:
    """Minimale multipart/form-data-parser (cgi is weg sinds Python 3.13)."""
    boundary = None
    for deel in content_type.split(";"):
        deel = deel.strip()
        if deel.startswith("boundary="):
            boundary = deel[len("boundary="):].strip().strip('"').encode()
            break
    if not boundary:
        return {}
    velden: dict[str, bytes] = {}
    for chunk in body.split(b"--" + boundary)[1:]:
        if chunk.startswith(b"--"):
            break
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if b"\r\n\r\n" not in chunk:
            continue
        ruwe_kop, inhoud = chunk.split(b"\r\n\r\n", 1)
        if inhoud.endswith(b"\r\n"):
            inhoud = inhoud[:-2]
        naam = None
        for regel in ruwe_kop.decode("utf-8", "replace").splitlines():
            if "Content-Disposition" in regel:
                for tok in regel.split(";"):
                    tok = tok.strip()
                    if tok.startswith('name="'):
                        naam = tok[6:-1]
        if naam:
            velden[naam] = inhoud
    return velden


def ffmpeg_naar_wav(bron: Path, doel: Path) -> bool:
    """Zet willekeurig audioformaat om naar 44.1 kHz stereo WAV."""
    ffmpeg = paden.hulpmiddel("ffmpeg")
    if not ffmpeg:
        return False
    doel.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(bron),
             "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(doel)],
            capture_output=True, text=True, timeout=900,
        )
        return proc.returncode == 0 and doel.exists() and doel.stat().st_size > 44
    except (OSError, subprocess.SubprocessError):
        return False


def audio_duur(pad: Path) -> float:
    """Duur via ffprobe, met soundfile als terugval; 0.0 als het niet lukt."""
    ffprobe = paden.hulpmiddel("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=nw=1:nk=1", str(pad)],
                capture_output=True, text=True, timeout=60,
            )
            return round(float(proc.stdout.strip()), 2)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    # imageio-ffmpeg levert geen ffprobe; soundfile leest de meeste formaten zelf
    # en anders blijft de duur gewoon op nul staan.
    try:
        import soundfile as sf

        info = sf.info(str(pad))
        if info.frames and info.samplerate:
            return round(float(info.frames) / float(info.samplerate), 2)
    except Exception:
        pass
    return 0.0


# ---------------------------------------------------------------------------
# Werknemer: pakt wachtende opdrachten en draait de scheiding
# ---------------------------------------------------------------------------
class Werknemer(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="werknemer")
        self._stop_event = threading.Event()
        self._bezig: int | None = None

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            job = self._volgende()
            if not job:
                self._stop_event.wait(2.0)
                continue
            try:
                self._draai(job)
            except Exception as fout:  # pragma: no cover
                OPSLAG.werk_bij(job["id"], status="fout", fout=str(fout),
                                melding="Onverwachte fout in de werker")

    def _volgende(self) -> dict | None:
        if self._bezig is not None:
            return None
        for job in reversed(OPSLAG.lijst()):
            # Alleen opdrachten die klaar zijn met inlezen. Zonder die eis pakt de
            # werker een opdracht die net is aangemaakt maar waarvan het bestand
            # nog wordt omgezet, en dan klapt hij op een leeg invoerpad.
            if job["status"] == "wacht" and job.get("bestand"):
                return job
        return None

    def _draai(self, job: dict) -> None:
        job_id = job["id"]
        self._bezig = job_id
        try:
            map_ = NUMMERS / str(job_id)
            input_pad = Path(job["bestand"])
            motor = engines.motor(job.get("motor"))
            OPSLAG.werk_bij(job_id, status="bezig", procent=1,
                            melding=f"Model {motor['naam']} laden…", fout="")
            commando = paden.werker_commando("separate.py", [
                "--input", str(input_pad),
                "--outdir", str(map_),
                "--engine", motor["id"],
                "--ckpt", str(CKPT),
            ])
            status_pad = map_ / "status.json"
            if status_pad.exists():
                status_pad.unlink()
            proc = subprocess.Popen(commando, cwd=str(HIER),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True)
            laatste = ""
            while proc.poll() is None:
                self._lees_status(job_id, status_pad)
                if self._stop_event.is_set():
                    proc.terminate()
                    break
                time.sleep(0.6)
            uitvoer = proc.stdout.read() if proc.stdout else ""
            try:
                (map_ / "worker.log").write_text(uitvoer or "", encoding="utf-8")
            except OSError:
                pass
            laatste = uitvoer.strip().splitlines()[-1] if uitvoer.strip() else laatste
            if proc.returncode != 0:
                OPSLAG.werk_bij(job_id, status="fout", procent=0,
                                melding="Scheiding mislukt",
                                fout=laatste or f"werker stopte met code {proc.returncode}")
                return
            self._lees_status(job_id, status_pad, definitief=True)
            self._bouw_bundels_vast(job_id)
        finally:
            self._bezig = None

    def _bouw_bundels_vast(self, job_id: int) -> None:
        """Zet de bundels alvast klaar, zodat de download meteen begint."""
        if not BUNDEL_VOORAF:
            return
        if (OPSLAG.haal(job_id) or {}).get("status") != "klaar":
            return
        threading.Thread(target=bouw_bundels_vooraf, args=(job_id,),
                         name=f"bundel-{job_id}", daemon=True).start()

    def _lees_status(self, job_id: int, pad: Path, definitief: bool = False) -> None:
        try:
            inhoud = json.loads(pad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        fase = inhoud.get("fase", "bezig")
        if fase == "klaar" or definitief:
            OPSLAG.werk_bij(job_id, status="klaar", procent=100,
                            melding="Klaar", stems=json.dumps(inhoud.get("stems", [])),
                            duur=inhoud.get("duur", 0) or 0, eta=0,
                            apparaat=inhoud.get("apparaat", "") or "",
                            seconden=inhoud.get("seconden", 0) or 0,
                            voltooid=nu())
        elif fase == "fout":
            OPSLAG.werk_bij(job_id, status="fout", procent=0, eta=0,
                            melding=inhoud.get("melding", "Scheiding mislukt"),
                            fout=inhoud.get("melding", ""))
        else:
            OPSLAG.werk_bij(job_id, status="bezig",
                            procent=int(inhoud.get("procent", 0)),
                            melding=inhoud.get("melding", "Bezig"),
                            eta=float(inhoud.get("eta", 0) or 0),
                            apparaat=inhoud.get("apparaat", "") or "",
                            duur=inhoud.get("duur", 0) or 0)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Afhandelaar(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Stemmenkast/" + VERSIE

    def __init__(self, *args, **kwargs):  # noqa: D401
        self._body_cache: bytes | None = None
        super().__init__(*args, **kwargs)

    # -- hulpmiddelen ------------------------------------------------------
    def _body(self) -> bytes:
        if self._body_cache is None:
            lengte = int(self.headers.get("Content-Length") or 0)
            self._body_cache = self.rfile.read(lengte) if lengte else b""
        return self._body_cache

    def handle_one_request(self) -> None:  # noqa: D401
        self._body_cache = None
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, format, *args) -> None:  # noqa: A002
        sys.stderr.write("%s - - [%s] %s\n" % (
            self.address_string(), self.log_date_time_string(), format % args))

    def _json(self, data, status: int = 200, extra_headers: dict | None = None) -> None:
        ruw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if "gzip" in (self.headers.get("Accept-Encoding") or "") and len(ruw) > 512:
            ruw = gzip.compress(ruw)
            gzip_vlag = True
        else:
            gzip_vlag = False
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(ruw)))
        if gzip_vlag:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(ruw)

    def _fout(self, status: int, melding: str) -> None:
        self._json({"fout": melding}, status)

    def _tekst(self, tekst: str, status: int = 200, ctype: str = "text/plain; charset=utf-8") -> None:
        ruw = tekst.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(ruw)))
        self.end_headers()
        self.wfile.write(ruw)

    def _cookie(self, naam: str) -> str | None:
        ruw = self.headers.get("Cookie")
        if not ruw:
            return None
        koek = http.cookies.SimpleCookie()
        try:
            koek.load(ruw)
        except http.cookies.CookieError:
            return None
        return koek[naam].value if naam in koek else None

    def _ingelogd(self) -> bool:
        if not WACHTWOORD:
            return True
        return OPSLAG.sessie_geldig(self._cookie("stemkast_sessie"))

    def _eist_inlog(self) -> bool:
        """True als de aanvraag mag doorgaan, anders is er al een 401 gestuurd."""
        if self._ingelogd():
            return True
        self._fout(401, "Log eerst in als beheerder.")
        return False

    def _csrf_ok(self) -> bool:
        return self.headers.get("X-Stemmenkast") == "1"

    # -- routers -----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        pad = urllib.parse.unquote(url.path)
        if pad == "/healthz":
            self._tekst("ok")
            return
        if pad == "/api/stems":
            self._json({
                "stems": SLOTS,
                "motoren": engines.motoren(),
                "volgorde": engines.VOLGORDE,
                "grafischeKaart": paden.grafische_kaart(),
                "proef": dict(PROEF),
                "kaart": kaart_stand(),
                "versie": VERSIE,
                "wachtwoordVereist": bool(WACHTWOORD),
                "ingelogd": self._ingelogd(),
            })
            return
        if pad == "/api/sessie":
            self._json({"wachtwoordVereist": bool(WACHTWOORD), "ingelogd": self._ingelogd()})
            return
        if pad == "/api/kaart":
            self._json(kaart_stand())
            return
        if pad == "/api/jobs":
            self._json({"jobs": OPSLAG.lijst()})
            return
        m = re.fullmatch(r"/api/jobs/(\d+)", pad)
        if m:
            job = OPSLAG.haal(int(m.group(1)))
            if not job:
                self._fout(404, "Nummer niet gevonden.")
                return
            self._json({"job": job, "stems": engines.stembanden(job.get("motor")),
                        "motoren": engines.motoren()})
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/bundel/(meerkanaals|tracks|kanalen)", pad)
        if m:
            self._bundel(int(m.group(1)), m.group(2))
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/bundel/(meerkanaals|tracks|kanalen)/klaar", pad)
        if m:
            self._bundel_klaar(int(m.group(1)), m.group(2))
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/audio/([A-Za-z_]+)", pad)
        if m:
            self._audio(int(m.group(1)), m.group(2), preview=False)
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/preview/([A-Za-z_]+)", pad)
        if m:
            self._audio(int(m.group(1)), m.group(2), preview=True)
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/zip", pad)
        if m:
            self._zip(int(m.group(1)))
            return
        self._statisch(pad)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        pad = urllib.parse.unquote(url.path)
        self._body()  # altijd de body lezen (HTTP/1.1 keep-alive)
        if pad == "/api/inloggen":
            self._inloggen()
            return
        if pad == "/api/uitloggen":
            if not self._csrf_ok():
                self._fout(400, "Ontbrekende CSRF-kopregel.")
                return
            OPSLAG.eindig_sessie(self._cookie("stemkast_sessie"))
            self._json({"ok": True}, extra_headers={
                "Set-Cookie": "stemkast_sessie=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            return
        if not self._csrf_ok():
            self._fout(400, "Ontbrekende CSRF-kopregel.")
            return
        if pad == "/api/jobs":
            if not self._eist_inlog():
                return
            self._upload()
            return
        if pad == "/api/kaart/haal":
            if not self._eist_inlog():
                return
            start_kaart_halen()
            self._json(kaart_stand())
            return
        m = re.fullmatch(r"/api/jobs/(\d+)/bundel/(meerkanaals|tracks|kanalen)/maak", pad)
        if m:
            # de pagina vraagt hier alleen om te beginnen; het bestand komt later
            self._bundel_maak(int(m.group(1)), m.group(2))
            return
        self._fout(404, "Onbekende route.")

    def do_DELETE(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        pad = urllib.parse.unquote(url.path)
        self._body()
        if not self._csrf_ok():
            self._fout(400, "Ontbrekende CSRF-kopregel.")
            return
        if not self._eist_inlog():
            return
        m = re.fullmatch(r"/api/jobs/(\d+)", pad)
        if m:
            job_id = int(m.group(1))
            job = OPSLAG.haal(job_id)
            if not job:
                self._fout(404, "Nummer niet gevonden.")
                return
            OPSLAG.verwijder(job_id)
            shutil.rmtree(NUMMERS / str(job_id), ignore_errors=True)
            self._json({"ok": True})
            return
        self._fout(404, "Onbekende route.")

    # -- acties ------------------------------------------------------------
    def _inloggen(self) -> None:
        if not WACHTWOORD:
            self._json({"ok": True})
            return
        try:
            velden = json.loads(self._body().decode("utf-8") or "{}")
        except ValueError:
            self._fout(400, "Ongeldige aanvraag.")
            return
        opgegeven = str(velden.get("wachtwoord", ""))
        if not hmac.compare_digest(opgegeven.encode(), WACHTWOORD.encode()):
            time.sleep(0.4)
            self._fout(401, "Onjuist wachtwoord.")
            return
        sleutel = OPSLAG.maak_sessie()
        beveiligd = (self.headers.get("X-Forwarded-Proto") == "https"
                    or self.headers.get("CF-Visitor") is not None)
        koek = f"stemkast_sessie={sleutel}; Path=/; Max-Age={SESSIE_DAGEN*86400}; HttpOnly; SameSite=Lax"
        if beveiligd:
            koek += "; Secure"
        self._json({"ok": True}, extra_headers={"Set-Cookie": koek})

    def _upload(self) -> None:
        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype:
            self._fout(400, "Verwacht een multipart-upload.")
            return
        if int(self.headers.get("Content-Length") or 0) > MAX_UPLOAD:
            self._fout(413, f"Bestand te groot (max {MAX_UPLOAD // (1024*1024)} MB).")
            return
        velden = parse_multipart(self._body(), ctype)
        bestand = velden.get("bestand")
        if not bestand:
            self._fout(400, "Geen audiobestand meegestuurd.")
            return
        naam = ""
        # bestandsnaam uit de content-disposition halen we hier niet meer op; de
        # client stuurt hem als los veld 'bestandsnaam' mee.
        try:
            naam = (velden.get("bestandsnaam") or b"").decode("utf-8", "replace")
        except Exception:
            naam = ""
        naam = Path(naam).name or "nummer.mp3"
        ext = Path(naam).suffix.lower()
        if ext not in AUDIO_EXT:
            self._fout(400, f"Bestandstype '{ext or '?'}' wordt niet ondersteund.")
            return

        titel = (velden.get("titel") or b"").decode("utf-8", "replace").strip()
        artiest = (velden.get("artiest") or b"").decode("utf-8", "replace").strip()
        if not titel and not artiest:
            artiest, titel = splits_titel(naam)
        motor = (velden.get("motor") or b"").decode("utf-8", "replace").strip().lower()
        if motor not in MOTOR_IDS:
            motor = engines.STANDAARD_MOTOR

        plaats = OPSLAG.voeg_toe(titel or "Naamloos", artiest, "", "", motor)
        job_id = int(plaats)
        map_ = NUMMERS / str(job_id)
        map_.mkdir(parents=True, exist_ok=True)
        origineel = map_ / ("origineel" + (ext or ".mp3"))
        origineel.write_bytes(bestand)

        model_input = map_ / "input.wav"
        if ext == ".wav":
            shutil.copyfile(origineel, model_input)
        else:
            if not ffmpeg_naar_wav(origineel, model_input):
                OPSLAG.werk_bij(job_id, status="fout", melding="Kon het audiobestand niet lezen",
                                fout="ffmpeg-conversie mislukt")
                self._fout(400, "Kon het audiobestand niet omzetten (is het geldige audio?).")
                return
        OPSLAG.werk_bij(job_id, bestand=str(model_input), origineel=origineel.name,
                        duur=audio_duur(model_input), status="wacht",
                        melding="In de wachtrij")
        self._json({"job": OPSLAG.haal(job_id)}, 201)

    def _job_map(self, job_id: int) -> Path:
        return NUMMERS / str(job_id)

    def _bundel(self, job_id: int, modus: str) -> None:
        """Lever een bundel met elke stemband op een eigen kanaal of track.

        Wordt bij het eerste verzoek gemaakt door worker/bundel.py (die het
        zware lees- en schrijfwerk doet) en daarna van schijf geserveerd.
        """
        job = OPSLAG.haal(job_id)
        if not job:
            self._fout(404, "Nummer niet gevonden.")
            return
        if job["status"] != "klaar" or not job["stems"]:
            self._fout(409, "De stembanden zijn nog niet klaar.")
            return
        map_ = self._job_map(job_id)
        wav = map_ / "stembanden-meerkanaals.wav"
        kanalen = Path(str(wav) + ".kanalen.txt")
        if modus == "meerkanaals":
            doel, ctype, naam = wav, "audio/wav", f"stembanden-meerkanaals-{job_id}.wav"
        elif modus == "tracks":
            doel = map_ / "stembanden-tracks.mka"
            ctype, naam = "audio/x-matroska", f"stembanden-tracks-{job_id}.mka"
        else:
            doel, ctype, naam = kanalen, "text/plain; charset=utf-8", "kanaalvolgorde.txt"

        if not doel.exists():
            gelukt, melding = bouw_bundel(job_id, modus)
            if not gelukt:
                if "al gemaakt" in melding:
                    self._fout(409, melding)
                else:
                    self._fout(500, "Kon de bundel niet maken: " + (melding or "onbekende fout"))
                return

        if not doel.exists():
            self._fout(404, "Nog niet beschikbaar.")
            return
        self._bestand(doel, ctype, download=naam)

    def _bundel_klaar(self, job_id: int, modus: str) -> None:
        """Is de bundel er al? De pagina vraagt dit voordat hij gaat downloaden."""
        job = OPSLAG.haal(job_id)
        if not job:
            self._fout(404, "Nummer niet gevonden.")
            return
        doel = bundel_pad(job_id, modus)
        klaar = doel.exists()
        with BUNDEL_SLOT:
            bezig = job_id in BUNDEL_BEZIG
        self._json({
            "klaar": klaar,
            "bezig": bezig,
            "grootte": doel.stat().st_size if klaar else 0,
            "modus": modus,
        })

    def _bundel_maak(self, job_id: int, modus: str) -> None:
        """Zet het bouwen van een bundel in gang zonder op het bestand te wachten."""
        job = OPSLAG.haal(job_id)
        if not job:
            self._fout(404, "Nummer niet gevonden.")
            return
        if job["status"] != "klaar" or not job["stems"]:
            self._fout(409, "De stembanden zijn nog niet klaar.")
            return
        doel = bundel_pad(job_id, modus)
        if not doel.exists():
            with BUNDEL_SLOT:
                loopt_al = job_id in BUNDEL_BEZIG
            if not loopt_al:
                threading.Thread(target=bouw_bundel, args=(job_id, modus),
                                 name=f"bundel-{job_id}-{modus}", daemon=True).start()
        self._json({"klaar": doel.exists()})

    def _audio(self, job_id: int, wat: str, preview: bool = False) -> None:
        job = OPSLAG.haal(job_id)
        if not job:
            self._fout(404, "Nummer niet gevonden.")
            return
        if wat == "origineel":
            pad = self._job_map(job_id) / (job["origineel"] or "input.wav")
            ctype = "application/octet-stream"
            download = None
        else:
            # Elke motor levert zijn eigen stembanden; de opgeslagen lijst is de
            # waarheid, niet een vaste namenlijst.
            bekend = {s["slot"] for s in engines.stembanden(job.get("motor"))}
            if wat not in bekend:
                self._fout(404, "Onbekende stemband.")
                return
            if preview:
                pad = self._job_map(job_id) / "stems_mp3" / f"{wat}.mp3"
                ctype = "audio/mpeg"
                download = None
            else:
                pad = self._job_map(job_id) / "stems" / f"{wat}.flac"
                ctype = "audio/flac"
                download = f"{wat}.flac"
        if not pad.exists():
            self._fout(404, "Nog niet beschikbaar.")
            return
        self._bestand(pad, ctype, download=download)

    def _zip(self, job_id: int) -> None:
        job = OPSLAG.haal(job_id)
        if not job:
            self._fout(404, "Nummer niet gevonden.")
            return
        map_ = self._job_map(job_id)
        stems_map = map_ / "stems"
        if not stems_map.exists():
            self._fout(409, "Er zijn nog geen stembanden om te verpakken.")
            return
        doel = map_ / "stembanden.zip"
        if not doel.exists() or doel.stat().st_mtime < stems_map.stat().st_mtime:
            basis = veilige_naam(f"{job['artiest']} - {job['titel']}".strip(" -")) or f"nummer-{job_id}"
            tijdelijk = doel.with_suffix(".tmp")
            with zipfile.ZipFile(tijdelijk, "w", zipfile.ZIP_STORED) as zf:
                for stem in engines.op_volgorde(list(job.get("stems") or [])):
                    item = stems_map / str(stem.get("bestand") or f"{stem['slot']}.flac")
                    if item.exists():
                        zf.write(item, f"{basis}/{item.name}")
                zf.writestr(f"{basis}/LEES-MIJ.txt", lees_mij_tekst(job))
            tijdelijk.replace(doel)
        self._bestand(doel, "application/zip",
                      download=f"stembanden-{job_id}.zip")

    def _bestand(self, pad: Path, ctype: str, download: str | None = None) -> None:
        grootte = pad.stat().st_size
        begin, eind = 0, grootte - 1
        bereik = self.headers.get("Range")
        gedeeltelijk = False
        if bereik and bereik.startswith("bytes="):
            stuk = bereik[len("bytes="):].split(",")[0].strip()
            if "-" in stuk:
                links, rechts = stuk.split("-", 1)
                try:
                    if links:
                        begin = int(links)
                        eind = int(rechts) if rechts else grootte - 1
                    else:
                        begin = max(0, grootte - int(rechts))
                        eind = grootte - 1
                    eind = min(eind, grootte - 1)
                    gedeeltelijk = begin <= eind
                except ValueError:
                    begin, eind, gedeeltelijk = 0, grootte - 1, False
        lengte = eind - begin + 1
        self.send_response(206 if gedeeltelijk else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(lengte))
        if gedeeltelijk:
            self.send_header("Content-Range", f"bytes {begin}-{eind}/{grootte}")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(pad, "rb") as fh:
            fh.seek(begin)
            rest = lengte
            while rest > 0:
                blok = fh.read(min(65536, rest))
                if not blok:
                    break
                self.wfile.write(blok)
                rest -= len(blok)

    # -- statisch ----------------------------------------------------------
    def _statisch(self, pad: str) -> None:
        if pad == "/" or pad == "":
            pad = "/index.html"
        rel = pad.lstrip("/")
        doel = (PUBLIC / rel).resolve()
        try:
            doel.relative_to(PUBLIC)
        except ValueError:
            self._fout(403, "Verboden pad.")
            return
        if not doel.is_file():
            self._fout(404, "Niet gevonden.")
            return
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".webmanifest": "application/manifest+json",
            ".json": "application/json",
            ".ico": "image/x-icon",
        }.get(doel.suffix.lower(), "application/octet-stream")
        kop = {"Cache-Control": "no-cache" if doel.suffix in (".html",) else "public, max-age=3600"}
        ruw = doel.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(ruw)))
        for k, v in kop.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(ruw)


def lokaal_adres(host: str, poort: int) -> str:
    if host not in ("0.0.0.0", "::", ""):
        return f"http://{host}:{poort}"
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            adres = info[4][0]
            if not ipaddress.ip_address(adres).is_loopback and ":" not in adres:
                return f"http://{adres}:{poort}"
    except (OSError, ValueError):
        pass
    return f"http://<server-ip>:{poort}"


# ---------------------------------------------------------------------------
# Waarop kan er gerekend worden?
# ---------------------------------------------------------------------------
# De webserver hoort torch niet te laden -- dat duurt seconden en hij heeft het
# nergens anders voor nodig. Daarom vragen we het één keer aan de werker, op de
# achtergrond. Die meldt of deze bouw CUDA aan boord heeft, of de kaart ook
# bruikbaar is en hoe hij heet: precies wat de pagina nodig heeft om eerlijk te
# zijn over waarop er gerekend wordt.
#
# Zonder dit wist de pagina het alleen van een afgeronde opdracht, en zolang er
# nog niets gescheiden was zei hij tegen de gebruiker 'deze versie rekent op de
# processor' -- ook in de versie met grafische kaart.
PROEF: dict = {}
PROEF_SLOT = threading.Lock()


def onderzoek_apparaat() -> None:
    doel = DATA_DIR / "proef.json"
    try:
        doel.unlink(missing_ok=True)
        uit = subprocess.run(
            paden.werker_commando("proef.py", ["--out", str(doel)]),
            capture_output=True, text=True, timeout=900,
        )
    except (OSError, subprocess.SubprocessError) as fout:
        with PROEF_SLOT:
            PROEF.clear()
            PROEF["fout"] = f"{type(fout).__name__}: {fout}"
        return
    gegevens: dict = {}
    if doel.exists():
        try:
            gegevens = json.loads(doel.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            gegevens = {}
    if not gegevens:
        gegevens = {"fout": ((uit.stderr or "") + (uit.stdout or "")
                             or "geen antwoord").strip()[-300:]}
    with PROEF_SLOT:
        PROEF.clear()
        PROEF.update(gegevens)


def start_onderzoek() -> None:
    """Laat het onderzoek op de achtergrond lopen; de pagina wacht er niet op."""
    threading.Thread(target=onderzoek_apparaat, name="apparaat", daemon=True).start()


# ---------------------------------------------------------------------------
# De kaart-bibliotheken: wat er nog bij moet
# ---------------------------------------------------------------------------
# De Windows-bundel die je downloadt is de processor-versie (221 MB). De
# CUDA-bibliotheken van NVIDIA zijn samen 1,75 GB en zitten daar bewust niet in:
# die komen er pas bij als je je grafische kaart wil gebruiken. worker/kaart.py
# doet het ophalen en narekenen; hier staat alleen de stand en het starten.
#
# De stand is goedkoop (alleen groottes vergelijken) maar niet gratis: hij wordt
# bij elke verversing van de pagina gevraagd, dus we bewaren hem even.
KAART: dict = {}
KAART_SLOT = threading.Lock()
KAART_LEEFTIJD = 5.0


def kaart_stand() -> dict:
    """Wat de pagina moet weten over de kaart-bibliotheken."""
    with KAART_SLOT:
        bewaard = dict(KAART)
    if bewaard.get("bezig"):
        return bewaard
    if bewaard and (time.time() - float(bewaard.get("gemeten") or 0)) < KAART_LEEFTIJD:
        return bewaard
    try:
        stand = kaart.stand(paden.bundel_map())
    except Exception as als_fout:  # noqa: BLE001 - de pagina mag hier nooit op stuklopen
        stand = {"van_toepassing": False, "fout": f"{type(als_fout).__name__}: {als_fout}"}
    stand["gemeten"] = time.time()
    with KAART_SLOT:
        KAART.clear()
        KAART.update(stand)
    return stand


def _kaart_melding(fase: str, gedaan: int, totaal: int) -> None:
    """Voortgang van het ophalen naar de pagina."""
    teksten = {
        "downloaden": "Kaart-bibliotheken downloaden…",
        "controleren": "Controleren of alles klopt…",
        "plaatsen": "Op hun plek zetten…",
    }
    with KAART_SLOT:
        KAART["bezig"] = True
        KAART["fase"] = fase
        KAART["melding"] = teksten.get(fase, fase)
        if totaal:
            KAART["procent"] = round(100 * gedaan / totaal, 1)
            KAART["gedaan"] = int(gedaan)
            KAART["totaal"] = int(totaal)
        KAART["gemeten"] = time.time()


def kaart_haal() -> None:
    """Haal de kaart-bibliotheken op (dit draait in een eigen draad)."""
    _kaart_melding("downloaden", 0, 0)
    try:
        einde = kaart.haal(paden.bundel_map(), voortgang=_kaart_melding)
    except Exception as als_fout:  # noqa: BLE001 - de gebruiker moet de reden zien
        with KAART_SLOT:
            KAART.clear()
            KAART.update({"van_toepassing": True, "nodig": True, "bezig": False,
                          "fout": f"{type(als_fout).__name__}: {als_fout}",
                          "gemeten": time.time()})
        return
    with KAART_SLOT:
        KAART.clear()
        KAART.update(einde)
        KAART.update({"bezig": False, "melding": "Kaart-bibliotheken staan er.",
                      "procent": 100.0, "gemeten": time.time()})
    # De apparaat-regel is nu achterhaald: die zei 'deze bouw rekent op de
    # processor'. Opnieuw vragen, want er is iets veranderd.
    start_onderzoek()


def start_kaart_halen() -> None:
    with KAART_SLOT:
        if KAART.get("bezig"):
            return
        KAART["bezig"] = True
        KAART["melding"] = "Kaart-bibliotheken downloaden…"
        KAART["procent"] = 0.0
    threading.Thread(target=kaart_haal, name="kaart", daemon=True).start()


def main() -> int:
    global OPSLAG
    host = os.environ.get("HOST", "0.0.0.0")
    poort_env = os.environ.get("PORT")
    poort = STANDAARD_POORT if poort_env is None else int(poort_env)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    NUMMERS.mkdir(parents=True, exist_ok=True)
    OPSLAG = Opslag(DB_PAD)
    # Eén keer vragen waarop deze machine kan rekenen; de pagina wacht er niet op.
    start_onderzoek()

    if not CKPT.exists():
        sys.stderr.write(
            f"[stemmenkast] Let op: DeFormer-checkpoint niet gevonden op {CKPT}.\n"
            f"              Alleen nodig voor de motor 'deformer'; haal het op met scripts/fetch-model.sh\n"
            f"              De standaardmotor Demucs haalt zijn model zelf op bij het eerste gebruik.\n")

    werknemer = Werknemer()
    werknemer.start()

    server = ThreadingHTTPServer((host, poort), Afhandelaar)
    server.daemon_threads = True
    adres = lokaal_adres(host, server.server_address[1])
    print(f"Stemmenkast {VERSIE} draait op {adres} (poort {server.server_address[1]})", flush=True)
    print(f"  data:       {DATA_DIR}", flush=True)
    print(f"  checkpoint: {CKPT}", flush=True)
    if not WACHTWOORD:
        print("  wachtwoord: niet ingesteld -- toevoegen/verwijderen is open", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        werknemer.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
