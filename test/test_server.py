#!/usr/bin/env python3
"""Tests voor de Stemmenkast-server (standaardbibliotheek, unittest).

Draai:  python3 -m unittest discover -s test -v
De server wordt in-process op een vrije poort gestart, met een tijdelijke
DATA_DIR. De werknemer start niet, dus geuploade opdrachten blijven in de
wachtrij staan -- precies wat we voor de API-tests willen.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HIER = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="stemmenkast-test-")

os.environ["DATA_DIR"] = TMP
os.environ["STEMKAST_CKPT"] = str(Path(TMP) / "geen.pt")
os.environ.pop("STEMKAST_WACHTWOORD", None)

import server  # noqa: E402  (pas na het zetten van de omgeving)

SERVER: ThreadingHTTPServer


def setUpModule() -> None:
    global SERVER
    server.DATA_DIR = Path(TMP)
    server.NUMMERS = server.DATA_DIR / "nummers"
    server.NUMMERS.mkdir(parents=True, exist_ok=True)
    server.OPSLAG = server.Opslag(server.DATA_DIR / "stemmenkast.db")
    SERVER = ThreadingHTTPServer(("127.0.0.1", 0), server.Afhandelaar)
    SERVER.daemon_threads = True
    threading.Thread(target=SERVER.serve_forever, daemon=True).start()


def tearDownModule() -> None:
    SERVER.shutdown()
    SERVER.server_close()
    shutil.rmtree(TMP, ignore_errors=True)


def poort() -> int:
    return SERVER.server_address[1]


def verzoek(methode: str, pad: str, body: bytes | None = None,
            headers: dict | None = None) -> tuple[int, dict, bytes]:
    kop = dict(headers or {})
    c = http.client.HTTPConnection("127.0.0.1", poort(), timeout=30)
    c.request(methode, pad, body=body, headers=kop)
    r = c.getresponse()
    data = r.read()
    koppen = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, koppen, data


def json_verzoek(methode: str, pad: str, **kw) -> tuple[int, dict, dict]:
    status, koppen, data = verzoek(methode, pad, **kw)
    try:
        inhoud = json.loads(data.decode("utf-8")) if data else {}
    except ValueError:
        inhoud = {}
    return status, koppen, inhoud


def multipart(velden: dict[str, str], naam: str, inhoud: bytes) -> tuple[bytes, str]:
    grens = "----test" + uuid.uuid4().hex
    buf = bytearray()
    for k, v in velden.items():
        buf += f"--{grens}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    buf += f"--{grens}\r\nContent-Disposition: form-data; name=\"bestand\"; filename=\"{naam}\"\r\n".encode()
    buf += b"Content-Type: audio/wav\r\n\r\n" + inhoud + b"\r\n"
    buf += f"--{grens}--\r\n".encode()
    return bytes(buf), f"multipart/form-data; boundary={grens}"


def klein_wav() -> bytes:
    import struct

    framebestanden = b"\x00\x01" * 4410 * 2  # 0,1 s stereo 16-bit stilte
    data = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(framebestanden), b"WAVE",
                       b"fmt ", 16, 1, 2, 44100, 44100 * 4, 4, 16, b"data", len(framebestanden))
    return data + framebestanden


class BasisTests(unittest.TestCase):
    def test_healthz(self) -> None:
        status, _, data = verzoek("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(data, b"ok")

    def test_motoren_en_stembanden(self) -> None:
        status, _, data = json_verzoek("GET", "/api/stems")
        self.assertEqual(status, 200)
        ids = [m["id"] for m in data["motoren"]]
        self.assertIn("demucs", ids)
        self.assertIn("deformer", ids)
        per_motor = {m["id"]: m for m in data["motoren"]}
        self.assertEqual(len(per_motor["demucs"]["stems"]), 6)
        self.assertEqual(len(per_motor["deformer"]["stems"]), 12)
        self.assertTrue(per_motor["demucs"]["standaard"])
        # dezelfde vaste volgorde voor elke motor: zang vooraan, 'Overig' achteraan
        self.assertEqual([s["slot"] for s in per_motor["demucs"]["stems"]],
                         ["vocals", "drums", "bass", "piano", "guitar", "other"])
        self.assertEqual([s["slot"] for s in per_motor["deformer"]["stems"]],
                         ["vocals", "drums", "bass", "piano", "keys", "ac_guitar",
                          "e_guitar", "strings", "wind", "pitched_perc", "sitar", "sfx"])
        self.assertIn("vocals", data["volgorde"])
        # de standaardmotor bepaalt de losse stems-lijst; zang staat vooraan
        self.assertEqual(len(data["stems"]), 6)
        self.assertEqual(data["stems"][0]["slot"], "vocals")
        self.assertFalse(data["wachtwoordVereist"])

    def test_index_wordt_geserveerd(self) -> None:
        status, koppen, data = verzoek("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", koppen["content-type"])
        self.assertIn(b"Stemmenkast", data)

    def test_sw_en_manifest(self) -> None:
        for pad, ctype in (("/sw.js", "javascript"), ("/manifest.webmanifest", "manifest")):
            status, koppen, _ = verzoek("GET", pad)
            self.assertEqual(status, 200, pad)
            self.assertIn(ctype, koppen["content-type"])

    def test_padverkenning_geweigerd(self) -> None:
        status, _, _ = verzoek("GET", "/../server.py")
        self.assertIn(status, (403, 404))
        status, _, _ = verzoek("GET", "/..%2fserver.py")
        self.assertIn(status, (403, 404))

    def test_onbekende_route(self) -> None:
        status, _, data = json_verzoek("GET", "/api/niks")
        self.assertEqual(status, 404)
        self.assertIn("fout", data)


class CsrfTests(unittest.TestCase):
    def test_post_zonder_kopregel_geweigerd(self) -> None:
        body, ct = multipart({}, "x.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct})
        self.assertEqual(status, 400)
        self.assertIn("CSRF", data["fout"])

    def test_delete_zonder_kopregel_geweigerd(self) -> None:
        status, _, _ = json_verzoek("DELETE", "/api/jobs/1")
        self.assertEqual(status, 400)


class UploadTests(unittest.TestCase):
    def test_upload_en_lijst(self) -> None:
        body, ct = multipart({"titel": "Testlied", "artiest": "Tester", "bestandsnaam": "x.wav"},
                             "x.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 201, data)
        job = data["job"]
        self.assertEqual(job["titel"], "Testlied")
        self.assertEqual(job["status"], "wacht")
        self.assertEqual(job["motor"], "demucs")
        self.assertEqual(len(job["stems"]), 0)

        status, _, lijst = json_verzoek("GET", "/api/jobs")
        self.assertEqual(status, 200)
        self.assertTrue(any(j["id"] == job["id"] for j in lijst["jobs"]))

        status, _, detail = json_verzoek("GET", f"/api/jobs/{job['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["job"]["artiest"], "Tester")
        self.assertEqual(len(detail["stems"]), 6)

    def test_motor_keuze(self) -> None:
        body, ct = multipart({"bestandsnaam": "zwaar.wav", "motor": "deformer"},
                             "zwaar.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 201)
        job = data["job"]
        self.assertEqual(job["motor"], "deformer")
        status, _, detail = json_verzoek("GET", f"/api/jobs/{job['id']}")
        self.assertEqual(len(detail["stems"]), 12)

    def test_zang_altijd_eerste(self) -> None:
        for motor_id, aantal in (("demucs", 6), ("deformer", 12)):
            body, ct = multipart({"bestandsnaam": "x.wav", "motor": motor_id}, "x.wav", klein_wav())
            _, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                      headers={"Content-Type": ct, "X-Stemmenkast": "1"})
            _, _, detail = json_verzoek("GET", f"/api/jobs/{data['job']['id']}")
            self.assertEqual(len(detail["stems"]), aantal)
            self.assertEqual(detail["stems"][0]["slot"], "vocals", motor_id)
            self.assertEqual(detail["stems"][0]["naam"], "Zang", motor_id)

    def test_onbekende_motor_valt_terug(self) -> None:
        body, ct = multipart({"bestandsnaam": "x.wav", "motor": "onzin"}, "x.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 201)
        self.assertEqual(data["job"]["motor"], "demucs")

    def test_titel_uit_bestandsnaam(self) -> None:
        body, ct = multipart({"bestandsnaam": "Artiest X - Mooi Lied.wav"},
                             "Artiest X - Mooi Lied.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 201)
        self.assertEqual(data["job"]["artiest"], "Artiest X")
        self.assertEqual(data["job"]["titel"], "Mooi Lied")

    def test_verkeerd_type_geweigerd(self) -> None:
        body, ct = multipart({"bestandsnaam": "x.txt"}, "x.txt", b"hallo")
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 400)
        self.assertIn("niet ondersteund", data["fout"])

    def test_verwijderen(self) -> None:
        body, ct = multipart({"bestandsnaam": "weg.wav"}, "weg.wav", klein_wav())
        _, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                  headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        job_id = data["job"]["id"]
        status, _, _ = json_verzoek("DELETE", f"/api/jobs/{job_id}",
                                    headers={"X-Stemmenkast": "1"})
        self.assertEqual(status, 200)
        status, _, _ = json_verzoek("GET", f"/api/jobs/{job_id}")
        self.assertEqual(status, 404)

    def test_half_ingelezen_opdracht_wordt_niet_opgepakt(self) -> None:
        """De race die op Windows toesloeg.

        Een opdracht wordt in de database gezet voordat het audiobestand is
        omgezet. Stond die tussenstand als 'wacht' te boek, dan begon de werker
        er meteen aan met een leeg invoerpad en klapte hij met
        "soundfile.LibsndfileError: Error opening '': System error."
        """
        job_id = server.OPSLAG.voeg_toe("Half ingelezen", "Tester", "", "", "demucs")
        job = server.OPSLAG.haal(job_id)
        self.assertNotEqual(job["status"], "wacht", "een half ingelezen opdracht mag niet op wacht staan")
        self.assertEqual(job["bestand"], "")
        gevonden = server.Werknemer()._volgende()
        if gevonden is not None:
            self.assertTrue(gevonden.get("bestand"),
                            "de werker pakte een opdracht zonder invoerbestand")

    def test_inlezen_is_de_eerste_status(self) -> None:
        # en de pagina hoort die tussenstand te benoemen
        job_id = server.OPSLAG.voeg_toe("Tussenstand", "", "", "")
        self.assertEqual(server.OPSLAG.haal(job_id)["melding"], "Inlezen…")
        pagina = (server.PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('j.status === "nieuw"', pagina)


class BestandTests(unittest.TestCase):
    def test_range_verzoek(self) -> None:
        # zet handmatig een klaar-nummer met een stemband neer
        job_id = server.OPSLAG.voeg_toe("Range", "", "", "")
        map_ = server.NUMMERS / str(job_id)
        (map_ / "stems_mp3").mkdir(parents=True, exist_ok=True)
        inhoud = b"abcdefghij" * 1000
        (map_ / "stems_mp3" / "drums.mp3").write_bytes(inhoud)
        status, koppen, data = verzoek("GET", f"/api/jobs/{job_id}/preview/drums",
                                       headers={"Range": "bytes=10-19"})
        self.assertEqual(status, 206)
        self.assertEqual(data, inhoud[10:20])
        self.assertEqual(koppen["content-range"], f"bytes 10-19/{len(inhoud)}")

    def test_zip_zonder_stems_faalt(self) -> None:
        job_id = server.OPSLAG.voeg_toe("Leeg", "", "", "")
        status, _, data = json_verzoek("GET", f"/api/jobs/{job_id}/zip")
        self.assertEqual(status, 409)


class BundelTests(unittest.TestCase):
    """De meerkanaals bundel en de losse tracks."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.job_id = server.OPSLAG.voeg_toe("Bundel", "Tester", "", "")
        map_ = server.NUMMERS / str(cls.job_id)
        (map_ / "stems").mkdir(parents=True, exist_ok=True)
        stems = []
        for slot, naam in (("drums", "Drums"), ("bass", "Bas"), ("vocals", "Zang")):
            (map_ / "stems" / f"{slot}.wav").write_bytes(klein_wav())
            stems.append({"slot": slot, "naam": naam, "bestand": f"{slot}.wav",
                          "grootte": len(klein_wav())})
        (map_ / "status.json").write_text(
            json.dumps({"fase": "klaar", "procent": 100, "duur": 0.1, "stems": stems}),
            encoding="utf-8")
        server.OPSLAG.werk_bij(cls.job_id, status="klaar", procent=100,
                               stems=json.dumps(stems))

    def test_meerkanaals_wav(self) -> None:
        status, koppen, data = verzoek("GET", f"/api/jobs/{self.job_id}/bundel/meerkanaals")
        self.assertEqual(status, 200, data[:200])
        self.assertEqual(koppen["content-type"], "audio/wav")
        self.assertEqual(data[:4], b"RIFF")
        # een kanaal per stemband
        self.assertEqual(int.from_bytes(data[22:24], "little"), 3)
        # 16-bits, net als de stembanden zelf: 24-bits zou er alleen nullen bij
        # zetten en het bestand een derde groter maken
        self.assertEqual(int.from_bytes(data[34:36], "little"), 16)

    def test_bundel_klaar_en_maak(self) -> None:
        """De pagina vraagt eerst of het er al is, en zet anders het bouwen in gang."""
        job_id = server.OPSLAG.voeg_toe("Vers", "Tester", "", "")
        map_ = server.NUMMERS / str(job_id)
        (map_ / "stems").mkdir(parents=True, exist_ok=True)
        stems = []
        for slot, naam in (("vocals", "Zang"), ("drums", "Drums")):
            (map_ / "stems" / f"{slot}.wav").write_bytes(klein_wav())
            stems.append({"slot": slot, "naam": naam, "bestand": f"{slot}.wav",
                          "grootte": len(klein_wav())})
        (map_ / "status.json").write_text(
            json.dumps({"fase": "klaar", "procent": 100, "duur": 0.1, "stems": stems}),
            encoding="utf-8")
        server.OPSLAG.werk_bij(job_id, status="klaar", procent=100, stems=json.dumps(stems))

        doel = server.bundel_pad(job_id, "tracks")
        doel.unlink(missing_ok=True)
        _, _, voor = json_verzoek("GET", f"/api/jobs/{job_id}/bundel/tracks/klaar")
        self.assertFalse(voor["klaar"])

        status, _, _ = json_verzoek("POST", f"/api/jobs/{job_id}/bundel/tracks/maak",
                                    headers={"X-Stemmenkast": "1"})
        self.assertEqual(status, 200)
        # het bouwen loopt in een draad; even wachten tot het bestand er staat
        for _ in range(120):
            if doel.exists():
                break
            time.sleep(0.25)
        self.assertTrue(doel.exists(), "de bundel werd niet gemaakt")
        _, _, na = json_verzoek("GET", f"/api/jobs/{job_id}/bundel/tracks/klaar")
        self.assertTrue(na["klaar"])
        self.assertGreater(na["grootte"], 1000)

    def test_bundels_vooraf_bouwen(self) -> None:
        """Na het scheiden worden de bundels meteen klaargezet."""
        job_id = server.OPSLAG.voeg_toe("Vooraf", "Tester", "", "")
        map_ = server.NUMMERS / str(job_id)
        (map_ / "stems").mkdir(parents=True, exist_ok=True)
        stems = []
        for slot, naam in (("vocals", "Zang"), ("drums", "Drums")):
            (map_ / "stems" / f"{slot}.wav").write_bytes(klein_wav())
            stems.append({"slot": slot, "naam": naam, "bestand": f"{slot}.wav",
                          "grootte": len(klein_wav())})
        (map_ / "status.json").write_text(
            json.dumps({"fase": "klaar", "procent": 100, "duur": 0.1, "stems": stems}),
            encoding="utf-8")
        server.OPSLAG.werk_bij(job_id, status="klaar", procent=100, stems=json.dumps(stems))

        server.bouw_bundels_vooraf(job_id)
        self.assertTrue(server.bundel_pad(job_id, "meerkanaals").exists())
        self.assertTrue(server.bundel_pad(job_id, "tracks").exists())
        self.assertTrue(server.bundel_pad(job_id, "kanalen").exists())

    def test_oude_bundels_worden_opgeruimd(self) -> None:
        """De vooraf gebouwde bundels mogen de schijf niet laten vollopen."""
        bewaar = server.BUNDEL_CACHE_MB
        server.BUNDEL_CACHE_MB = 1  # 1 MB: alles daarboven gaat weg
        try:
            map_ = server.NUMMERS / "999"
            map_.mkdir(parents=True, exist_ok=True)
            dik = map_ / "stembanden-meerkanaals.wav"
            dik.write_bytes(b"0" * (2 * 1024 * 1024))
            Path(str(dik) + ".kanalen.txt").write_text("1. Zang (vocals)\n", encoding="utf-8")
            dun = map_ / "stembanden-tracks.mka"
            dun.write_bytes(b"0" * 1024)
            weg = server.ruim_bundels_op()
            self.assertGreater(weg, 0)
            # de dikste is weg, de dunne blijft
            self.assertFalse(dik.exists())
            self.assertFalse(Path(str(dik) + ".kanalen.txt").exists())
            self.assertTrue(dun.exists())
        finally:
            server.BUNDEL_CACHE_MB = bewaar
            shutil.rmtree(server.NUMMERS / "999", ignore_errors=True)

    def test_kanaalvolgorde(self) -> None:
        status, _, data = verzoek("GET", f"/api/jobs/{self.job_id}/bundel/kanalen")
        self.assertEqual(status, 200)
        tekst = data.decode("utf-8")
        # zang altijd kanaal 1, ook als de opgeslagen volgorde anders is
        self.assertIn("1. Zang (vocals)", tekst)
        self.assertIn("2. Drums (drums)", tekst)
        self.assertIn("3. Bas (bass)", tekst)

    def test_losse_tracks(self) -> None:
        status, koppen, data = verzoek("GET", f"/api/jobs/{self.job_id}/bundel/tracks")
        self.assertEqual(status, 200, data[:200])
        self.assertIn("matroska", koppen["content-type"])
        self.assertEqual(data[:4], b"\x1a\x45\xdf\xa3")  # EBML-kop

    def test_bundel_zonder_stems(self) -> None:
        job_id = server.OPSLAG.voeg_toe("Nog niets", "", "", "")
        status, _, data = json_verzoek("GET", f"/api/jobs/{job_id}/bundel/meerkanaals")
        self.assertEqual(status, 409)

    def test_onbekende_bundel(self) -> None:
        status, _, _ = json_verzoek("GET", f"/api/jobs/{self.job_id}/bundel/onzin")
        self.assertEqual(status, 404)

    def test_opgeslagen_volgorde_wordt_rechtgezet(self) -> None:
        # Deze opdracht heeft de stembanden in een oude volgorde opgeslagen
        # (drums, bass, vocals); de server hoort ze in de vaste volgorde te geven.
        _, _, detail = json_verzoek("GET", f"/api/jobs/{self.job_id}")
        self.assertEqual([s["slot"] for s in detail["job"]["stems"]],
                         ["vocals", "drums", "bass"])

    def test_zip_bevat_leesmij(self) -> None:
        import io
        import zipfile

        status, _, data = verzoek("GET", f"/api/jobs/{self.job_id}/zip")
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            namen = zf.namelist()
            self.assertTrue(any(n.endswith("LEES-MIJ.txt") for n in namen), namen)
            brief = zf.read([n for n in namen if n.endswith("LEES-MIJ.txt")][0]).decode("utf-8")
        self.assertIn("1. Zang", brief)


class VoortgangTests(unittest.TestCase):
    """De resteertijd moet te lezen zijn -- daar keek de gebruiker naar."""

    def test_segment_klaar_filter(self) -> None:
        """Demucs meldt 'start' en 'end'; alleen 'end' is echte voortgang.

        Met een gewone waarheidstest op 'state' viel alles weg en bleef de balk
        op 2% staan tot het wegschrijven begon.
        """
        import sys
        sys.path.insert(0, str(HIER / "worker"))
        import separate
        self.assertFalse(separate.segment_klaar({"state": "start", "segment_offset": 0}))
        self.assertTrue(separate.segment_klaar({"state": "end", "segment_offset": 0}))
        self.assertFalse(separate.segment_klaar({}))
        self.assertFalse(separate.segment_klaar({"segment_offset": 100}))

    def test_segment_seconden_van_een_zak_modellen(self) -> None:
        """htdemucs_6s is een zak met modellen zonder eigen 'segment'."""
        import sys
        sys.path.insert(0, str(HIER / "worker"))
        import separate

        class Nep:
            def __init__(self, **velden):
                self.__dict__.update(velden)

        # een zak: het segment zit in de modellen erin
        zak = Nep(models=[Nep(segment=7.8), Nep(segment=7.8)], samplerate=44100)
        self.assertEqual(separate.segment_seconden(zak), 7.8)
        # een los model
        self.assertEqual(separate.segment_seconden(Nep(segment=10.0)), 10.0)
        # en als er niets te vinden is, valt hij terug op de Demucs-standaard
        self.assertEqual(separate.segment_seconden(Nep()), 7.8)

    def test_duur_tekst(self) -> None:
        import sys
        sys.path.insert(0, str(HIER / "worker"))
        import separate
        self.assertEqual(separate.duur_tekst(30), "30 sec")
        self.assertEqual(separate.duur_tekst(60), "1 min")
        self.assertEqual(separate.duur_tekst(12 * 60), "12 min")
        self.assertEqual(separate.duur_tekst(3600), "1 uur")
        self.assertEqual(separate.duur_tekst(8 * 3600 + 35 * 60), "8 uur 35 min")
        # en vooral niet meer het oude '514:39'
        self.assertNotIn(":", separate.duur_tekst(514 * 60 + 39))

    def test_eta_komt_bij_de_opdracht(self) -> None:
        job_id = server.OPSLAG.voeg_toe("Bezig", "", "", "")
        map_ = server.NUMMERS / str(job_id)
        map_.mkdir(parents=True, exist_ok=True)
        pad = map_ / "status.json"
        pad.write_text(json.dumps({"fase": "scheiden", "procent": 12, "duur": 388,
                                   "eta": 30879,
                                   "melding": "Scheiden… 12% · nog ± 8 uur 35 min"}),
                       encoding="utf-8")
        server.Werknemer()._lees_status(job_id, pad)
        job = server.OPSLAG.haal(job_id)
        self.assertEqual(job["status"], "bezig")
        self.assertEqual(int(job["eta"]), 30879)
        self.assertIn("8 uur 35 min", job["melding"])

    def test_pagina_toont_hoelang_het_nog_duurt(self) -> None:
        pagina = (server.PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn("function duurTekst", pagina)
        self.assertIn("Nog ongeveer", pagina)
        # het percentage hoort als getal naast de balk te staan
        self.assertIn("'%</b>'", pagina)


class ApparaatTests(unittest.TestCase):
    """De app hoort te kunnen vertellen of er een grafische kaart is."""

    def test_grafische_kaart_geeft_tekst(self) -> None:
        import paden
        self.assertIsInstance(paden.grafische_kaart(), str)

    def test_kies_apparaat(self) -> None:
        import sys
        sys.path.insert(0, str(HIER / "worker"))
        import separate
        # een expliciete keuze wordt niet ter discussie gesteld
        self.assertEqual(separate.kies_apparaat("cpu"), "cpu")
        self.assertEqual(separate.kies_apparaat("cuda"), "cuda")
        # en auto komt altijd op iets bruikbaars uit
        self.assertIn(separate.kies_apparaat("auto"), ("cpu", "cuda", "mps"))
        self.assertIn(separate.kies_apparaat(""), ("cpu", "cuda", "mps"))

    def test_omgevingsvariabele_wint_van_auto(self) -> None:
        import os
        import sys
        sys.path.insert(0, str(HIER / "worker"))
        import separate
        oud = os.environ.get("STEMKAST_APPARAAT")
        os.environ["STEMKAST_APPARAAT"] = "cpu"
        try:
            self.assertEqual(separate.kies_apparaat("auto"), "cpu")
            self.assertEqual(separate.kies_apparaat(""), "cpu")
            self.assertEqual(separate.apparaat_naam("cpu"), "de processor")
            self.assertIn("grafische kaart", separate.apparaat_naam("cuda"))
        finally:
            if oud is None:
                os.environ.pop("STEMKAST_APPARAAT", None)
            else:
                os.environ["STEMKAST_APPARAAT"] = oud

    def test_api_noemt_de_kaart(self) -> None:
        _, _, data = json_verzoek("GET", "/api/stems")
        self.assertIn("grafischeKaart", data)
        self.assertIsInstance(data["grafischeKaart"], str)
        # En of deze bouw de kaart kán gebruiken, los van een opdracht: zonder
        # dat wist de pagina het alleen van een afgeronde opdracht en zei hij
        # 'deze versie rekent op de processor' ook als dat niet waar was.
        self.assertIn("proef", data)
        self.assertIsInstance(data["proef"], dict)

    def test_pagina_verzint_niets_over_de_kaart(self) -> None:
        """'Deze versie kan het niet' en 'deze pc laat het niet toe' zijn niet hetzelfde."""
        pagina = (server.PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn("function apparaatTekst", pagina)
        # wat deze bouw kan, uit proef.py ...
        self.assertIn("proef.cuda", pagina)
        self.assertIn("cuda_beschikbaar", pagina)
        # ... met de eerlijke tussenstand zolang dat nog niet bekend is
        self.assertIn("Aan het kijken waarop deze pc kan rekenen", pagina)
        # en bij een te oud stuurprogramma hoort er te staan wat je eraan doet
        self.assertIn("nvidia.com/drivers", pagina)
        # de ingebouwde Intel-kaart mag niet als 'de' kaart genoemd worden
        self.assertIn("nvidia|geforce|rtx", pagina)

    def test_onderzoek_meldt_een_mislukking(self) -> None:
        """Als de werker niet te starten is, mag dat niet stil blijven."""
        with mock.patch.object(server, "PROEF", {}):
            with mock.patch.object(server.paden, "werker_commando",
                                   side_effect=OSError("geen python")):
                server.onderzoek_apparaat()
            self.assertIn("fout", server.PROEF)

    def test_apparaat_komt_bij_de_opdracht(self) -> None:
        job_id = server.OPSLAG.voeg_toe("Op de kaart", "", "", "")
        map_ = server.NUMMERS / str(job_id)
        map_.mkdir(parents=True, exist_ok=True)
        pad = map_ / "status.json"
        pad.write_text(json.dumps({"fase": "klaar", "procent": 100, "duur": 200,
                                   "seconden": 30, "stems": [], "apparaat": "cuda"}),
                       encoding="utf-8")
        server.Werknemer()._lees_status(job_id, pad)
        self.assertEqual(server.OPSLAG.haal(job_id)["apparaat"], "cuda")


class GeheugenTests(unittest.TestCase):
    """Een volle grafische kaart mag een nummer niet laten mislukken.

    Tom kreeg op zijn RTX 5070 (8 GB) 'memory allocation failed with OOM on
    device 0'. Het nummer hoort dan niet te mislukken: hetzelfde werk kan op de
    processor, alleen langzamer.
    """

    def test_herkent_vol_geheugen(self) -> None:
        import separate

        # de regel die Tom kreeg: hier staat het woord cuda niet in
        self.assertTrue(separate.is_vol_geheugen(
            "memory allocation failed with OOM on device 0 while trying to "
            "allocate 2636120064 bytes (free: 0, total: 8546484224)"))
        self.assertTrue(separate.is_vol_geheugen(
            "CUDA out of memory. Tried to allocate 2.64 GiB"))
        self.assertTrue(separate.is_vol_geheugen("torch.cuda.OutOfMemoryError"))
        self.assertTrue(separate.is_vol_geheugen("CUDA error: out_of_memory"))

    def test_verwart_een_echte_fout_niet_met_vol_geheugen(self) -> None:
        import separate

        self.assertFalse(separate.is_vol_geheugen("File not found"))
        self.assertFalse(separate.is_vol_geheugen(""))
        self.assertFalse(separate.is_vol_geheugen(
            "CUDA error: an illegal memory access was encountered"))

    def test_zonder_kaart_verzint_hij_niets(self) -> None:
        import separate

        # Op deze machine (geen kaart) hoort er geen geheugen verzonnen te worden.
        self.assertEqual(separate.kaart_geheugen(), (0, 0))
        self.assertEqual(separate.geheugen_tekst(), "")

    def test_kleiner_stuk_op_een_kleine_kaart(self) -> None:
        """Demucs' segment is de knop waarmee het geheugen per keer daalt."""
        import separate

        # processor: laat de standaard staan
        self.assertIsNone(separate.kies_segment("cpu"))
        # ruime kaart: ook niets aan de hand
        self.assertIsNone(separate.kies_segment("cuda", int(24e9)))
        # Toms RTX 5070 met 8 GB -> kleinere stukken
        self.assertEqual(separate.kies_segment("cuda", 8546484224), 4.0)
        self.assertEqual(separate.kies_segment("cuda", int(12e9)), 6.0)
        self.assertEqual(separate.kies_segment("cuda", int(6e9)), 3.0)
        # geen kaart: niets forceren
        self.assertIsNone(separate.kies_segment("cuda", 0))

    def test_pagina_waarschuwt_voor_deformer(self) -> None:
        pagina = (server.PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn("waarschuwGeheugen", pagina)
        self.assertIn("vram_gb", pagina)

    def test_valt_bij_volle_kaart_terug_op_de_processor(self) -> None:
        """De kern van de reparatie: een volle kaart laat het nummer niet mislukken."""
        import separate

        with tempfile.TemporaryDirectory() as tmp:
            uit = Path(tmp) / "uit"
            uit.mkdir()
            invoer = Path(tmp) / "nummer.wav"
            invoer.write_bytes(b"RIFF")
            pogingen: list[str] = []

            def nep_scheiding(args, status_pad, duur):
                pogingen.append(args.device)
                if args.device == "cuda":
                    # precies de regel die Tom kreeg
                    separate.schrijf_status(
                        status_pad, fase="fout", procent=0,
                        melding="memory allocation failed with OOM on device 0 while "
                                "trying to allocate 2636120064 bytes (free: 0, "
                                "total: 8546484224)")
                    return 3
                separate.schrijf_status(status_pad, fase="klaar", procent=100, melding="Klaar")
                return 0

            with mock.patch.object(separate, "scheid_demucs", nep_scheiding), \
                    mock.patch.object(separate, "kies_apparaat", return_value="cuda"), \
                    mock.patch.object(separate, "lees_duur_seconden", return_value=10.0):
                code = separate.main(["--input", str(invoer), "--outdir", str(uit),
                                      "--engine", "demucs"])

            self.assertEqual(code, 0, "een volle kaart hoort geen mislukt nummer te geven")
            self.assertEqual(pogingen, ["cuda", "cpu"], "hij hoort het op de processor over te doen")


class KaartTests(unittest.TestCase):
    """De kaart-bibliotheken ophalen, narekenen en niets stukmaken.

    De app die de gebruiker downloadt is de processor-versie (221 MB). De
    CUDA-bibliotheken van NVIDIA (1,75 GB) komen er pas bij als hij zijn kaart
    wil gebruiken. Dat ophalen moet kloppen: een half uitgepakte bibliotheek
    betekent een torch dat niet meer start -- en dan werkt ook de processor niet
    meer. Daarom wordt er eerst alles nagerekend en pas daarna iets verzet.
    """

    @staticmethod
    def _kaart():
        import kaart

        return kaart

    @staticmethod
    def _zip(paden: dict[str, bytes]) -> bytes:
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as pak:
            for naam, inhoud in paden.items():
                pak.writestr(naam, inhoud)
        return buffer.getvalue()

    def _serveer(self, map_: Path) -> int:
        import functools
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        class Stil(SimpleHTTPRequestHandler):
            def log_message(self, *argumenten) -> None:  # noqa: ANN002
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Stil, directory=str(map_)))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    @staticmethod
    def _schrijf_manifest(bundel: Path, deel2: bytes, url: str, weg: list[str] | None = None,
                          paden: list[tuple[str, bytes]] | None = None,
                          ) -> None:
        import hashlib
        import json

        (bundel / "_internal").mkdir(parents=True, exist_ok=True)
        if paden is None:
            import zipfile
            with zipfile.ZipFile(__import__("io").BytesIO(deel2)) as pak:
                paden = [(naam, pak.read(naam)) for naam in pak.namelist()]
        manifest = {
            "versie": "1.9.0",
            "deel2": {
                "bestand": "Stemmenkast-Kaart-Deel2.zip",
                "url": url,
                "sha256": hashlib.sha256(deel2).hexdigest(),
                "grootte": len(deel2),
                "uitgepakt": sum(len(i) for _, i in paden),
                "bestanden": [{"pad": naam, "sha256": hashlib.sha256(inhoud).hexdigest(),
                               "grootte": len(inhoud)} for naam, inhoud in paden],
                "weg": weg or [],
            },
        }
        (bundel / "_internal" / "kaart-deel2.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def test_zonder_manifest_is_het_niet_van_toepassing(self) -> None:
        kaart = self._kaart()
        with tempfile.TemporaryDirectory() as tijdelijk:
            stand = kaart.stand(Path(tijdelijk))
        self.assertFalse(stand["van_toepassing"])
        self.assertFalse(stand["nodig"])

    def test_stand_ziet_wat_er_mist(self) -> None:
        kaart = self._kaart()
        inhoud = b"cudaspul" * 50
        deel2 = self._zip({"_internal/torch/lib/cublas64_13.dll": inhoud})
        with tempfile.TemporaryDirectory() as tijdelijk:
            bundel = Path(tijdelijk)
            self._schrijf_manifest(bundel, deel2, "http://127.0.0.1:1/x.zip")
            stand = kaart.stand(bundel)
            self.assertTrue(stand["van_toepassing"])
            self.assertTrue(stand["nodig"], "er staat nog niets, dus het is nodig")
            self.assertEqual(stand["aanwezig"], 0)
            self.assertEqual(stand["bestanden"], 1)

            # met het bestand er op de goede grote is het niet meer nodig
            doel = bundel / "_internal/torch/lib/cublas64_13.dll"
            doel.parent.mkdir(parents=True, exist_ok=True)
            doel.write_bytes(inhoud)
            stand = kaart.stand(bundel)
            self.assertFalse(stand["nodig"])
            self.assertEqual(stand["aanwezig"], 1)

    def test_haalt_op_controleert_en_ruimt_op(self) -> None:
        kaart = self._kaart()
        nieuw = b"echte cuda bibliotheek" * 200
        deel2 = self._zip({"_internal/torch/lib/cublas64_13.dll": nieuw})
        with tempfile.TemporaryDirectory() as tijdelijk:
            tijdelijk_pad = Path(tijdelijk)
            web = tijdelijk_pad / "web"
            web.mkdir()
            (web / "Stemmenkast-Kaart-Deel2.zip").write_bytes(deel2)
            poort = self._serveer(web)

            bundel = tijdelijk_pad / "app"
            (bundel / "_internal").mkdir(parents=True)
            oud = bundel / "_internal/oude-torch-python.dll"
            oud.write_bytes(b"hoort te verdwijnen")
            self._schrijf_manifest(bundel, deel2,
                                   f"http://127.0.0.1:{poort}/Stemmenkast-Kaart-Deel2.zip",
                                   weg=["_internal/oude-torch-python.dll"])

            fasen: list[str] = []
            einde = kaart.haal(bundel, voortgang=lambda fase, gedaan, totaal: fasen.append(fase))

            self.assertFalse(einde["nodig"])
            self.assertEqual((bundel / "_internal/torch/lib/cublas64_13.dll").read_bytes(), nieuw)
            self.assertFalse(oud.exists(), "wat alleen in de processor-versie stond hoort weg")
            for fase in ("downloaden", "controleren", "plaatsen"):
                self.assertIn(fase, fasen)

    def test_verkeerde_inhoud_raakt_de_bundel_niet(self) -> None:
        """De rem: liever niets dan een half uitgepakte bibliotheek."""
        kaart = self._kaart()
        deel2 = self._zip({"_internal/torch/lib/cublas64_13.dll": b"inhoud"})
        with tempfile.TemporaryDirectory() as tijdelijk:
            tijdelijk_pad = Path(tijdelijk)
            web = tijdelijk_pad / "web"
            web.mkdir()
            (web / "deel2.zip").write_bytes(deel2)
            poort = self._serveer(web)

            bundel = tijdelijk_pad / "app"
            (bundel / "_internal").mkdir(parents=True)
            # manifest met een sha256 die niet klopt
            import hashlib
            import json
            manifest = {
                "versie": "1.9.0",
                "deel2": {
                    "url": f"http://127.0.0.1:{poort}/deel2.zip",
                    "sha256": hashlib.sha256(deel2).hexdigest(),
                    "grootte": len(deel2),
                    "bestanden": [{"pad": "_internal/torch/lib/cublas64_13.dll",
                                   "sha256": "0" * 64, "grootte": 6}],
                    "weg": [],
                },
            }
            (bundel / "_internal" / "kaart-deel2.json").write_text(json.dumps(manifest),
                                                                   encoding="utf-8")
            with self.assertRaises(RuntimeError):
                kaart.haal(bundel)
            self.assertFalse((bundel / "_internal/torch/lib/cublas64_13.dll").exists(),
                             "de bundel hoort ongemoeid te blijven")

    def test_verkeerde_zip_sha_wordt_geweigerd(self) -> None:
        kaart = self._kaart()
        deel2 = self._zip({"_internal/torch/lib/cublas64_13.dll": b"inhoud"})
        with tempfile.TemporaryDirectory() as tijdelijk:
            tijdelijk_pad = Path(tijdelijk)
            web = tijdelijk_pad / "web"
            web.mkdir()
            (web / "deel2.zip").write_bytes(deel2)
            poort = self._serveer(web)
            bundel = tijdelijk_pad / "app"
            self._schrijf_manifest(bundel, deel2, f"http://127.0.0.1:{poort}/deel2.zip")
            # het manifest liegt over de ZIP zelf
            import json
            pad = bundel / "_internal" / "kaart-deel2.json"
            gegevens = json.loads(pad.read_text(encoding="utf-8"))
            gegevens["deel2"]["sha256"] = "1" * 64
            pad.write_text(json.dumps(gegevens), encoding="utf-8")
            with self.assertRaises(RuntimeError):
                kaart.haal(bundel)
            self.assertFalse((bundel / "_internal/torch/lib/cublas64_13.dll").exists())

    def test_bundelmap_is_de_map_van_de_app(self) -> None:
        # Losse broncode: de projectmap. In de bundel: de map naast de exe, want
        # daar loopt de ZIP van de kaart vanaf.
        import paden

        self.assertEqual(paden.bundel_map(), HIER)


class SplitsKaartTests(unittest.TestCase):
    """De splitsing zelf: wat hoort waar, en ziet de controle een fout?

    Dit is de bouwstap die de gebruiker 1,75 GB download scheelt. Gaat er iets
    mis, dan krijgt hij een app die niet start -- dus de vergelijking en de
    controle horen getest te worden, niet alleen gedraaid.
    """

    @staticmethod
    def _splits():
        import importlib.util

        pad = HIER / "scripts" / "splits-kaart.py"
        specificatie = importlib.util.spec_from_file_location("splits_kaart", pad)
        module = importlib.util.module_from_spec(specificatie)
        specificatie.loader.exec_module(module)
        return module

    @staticmethod
    def _twee_bundels(tijdelijk: Path):
        """Een kleine processor-bundel en kaart-bundel om mee te rekenen."""
        cpu_map = tijdelijk / "cpu"
        kaart_map = tijdelijk / "kaart"
        (cpu_map / "_internal").mkdir(parents=True)
        (kaart_map / "_internal/torch/lib").mkdir(parents=True)
        (cpu_map / "Stemmenkast.exe").write_bytes(b"app")
        (kaart_map / "Stemmenkast.exe").write_bytes(b"app")
        (cpu_map / "_internal/x.dll").write_bytes(b"oud")
        (kaart_map / "_internal/x.dll").write_bytes(b"nieuw")
        (kaart_map / "_internal/y.dll").write_bytes(b"jong")
        (cpu_map / "_internal/oud.py").write_bytes(b"p")
        (cpu_map / "_internal/kaart-deel2.json").write_bytes(b"{}")
        return cpu_map, kaart_map

    def test_vergelijk_kijkt_naar_inhoud_niet_naar_naam(self) -> None:
        s = self._splits()
        with tempfile.TemporaryDirectory() as tijdelijk:
            cpu_map, kaart_map = self._twee_bundels(Path(tijdelijk))
            bij, weg = s.vergelijk(s.inventaris(cpu_map), s.inventaris(kaart_map))
        # x.dll heeft dezelfde naam maar andere inhoud: die hoort bij 'erbij'
        self.assertIn("_internal/x.dll", bij)
        self.assertIn("_internal/y.dll", bij)
        self.assertIn("_internal/oud.py", weg)

    def test_controle_keurt_goed_en_ziet_fouten(self) -> None:
        s = self._splits()
        with tempfile.TemporaryDirectory() as tijdelijk:
            tijdelijk_pad = Path(tijdelijk)
            cpu_map, kaart_map = self._twee_bundels(tijdelijk_pad)
            cpu = s.inventaris(cpu_map)
            kaart = s.inventaris(kaart_map)
            bij, weg = s.vergelijk(cpu, kaart)

            deel2 = tijdelijk_pad / "deel2.zip"
            s.maak_deel2(kaart_map, bij, deel2)
            self.assertEqual(s.controleer(cpu, kaart, deel2, bij, weg), [],
                             "deze splitsing klopt: deel 1 plus deel 2 is de kaart-bundel")

            # een bestand dat alleen in de processor-versie stond niet weghalen
            self.assertTrue(s.controleer(cpu, kaart, deel2, bij, []),
                            "een achtergebleven bestand hoort op te vallen")

            # en een ZIP die niet alles bevat
            s.maak_deel2(kaart_map, bij[:1], deel2)
            self.assertTrue(s.controleer(cpu, kaart, deel2, bij, weg),
                            "een onvolledige deel 2 hoort op te vallen")

    def test_manifest_beschrijft_deel2_volledig(self) -> None:
        s = self._splits()
        with tempfile.TemporaryDirectory() as tijdelijk:
            tijdelijk_pad = Path(tijdelijk)
            cpu_map, kaart_map = self._twee_bundels(tijdelijk_pad)
            cpu = s.inventaris(cpu_map)
            kaart = s.inventaris(kaart_map)
            bij, weg = s.vergelijk(cpu, kaart)
            deel2 = tijdelijk_pad / "deel2.zip"
            s.maak_deel2(kaart_map, bij, deel2)

            manifest = s.maak_manifest("1.9.0", "https://voorbeeld.test/windows-build",
                                       deel2, bij, kaart, weg)
            self.assertEqual(manifest["versie"], "1.9.0")
            deel = manifest["deel2"]
            self.assertEqual(deel["url"], "https://voorbeeld.test/windows-build/deel2.zip")
            self.assertEqual(deel["sha256"], s.sha256(deel2))
            self.assertEqual(deel["grootte"], deel2.stat().st_size)
            self.assertEqual(deel["weg"], weg)
            self.assertEqual(sorted(b["pad"] for b in deel["bestanden"]), bij)
            per_pad = {b["pad"]: b for b in deel["bestanden"]}
            # de hash per bestand moet die van de kaart-bundel zijn, anders kan de
            # app na het ophalen niet controleren of het goed is aangekomen
            self.assertEqual(per_pad["_internal/x.dll"]["sha256"], kaart["_internal/x.dll"][1])
            self.assertEqual(per_pad["_internal/x.dll"]["grootte"], kaart["_internal/x.dll"][0])
            self.assertEqual(deel["uitgepakt"], sum(kaart[p][0] for p in bij))


class AppVensterTests(unittest.TestCase):
    """Het venster: eigen venster, anders Edge als app-venster, anders browser.

    Tom kreeg 'het opent nog altijd in de browser'. De tussenstap (Edge of Chrome
    als app-venster: geen tabbladen, geen adresbalk) is er zodat dat niet meer
    gebeurt als de WebView2-runtime ontbreekt.
    """

    @staticmethod
    def _app():
        import importlib.util

        pad = HIER / "windows" / "stemmenkast_app.py"
        specificatie = importlib.util.spec_from_file_location("stemmenkast_app", pad)
        module = importlib.util.module_from_spec(specificatie)
        specificatie.loader.exec_module(module)
        return module

    def test_op_deze_machine_geen_windowsvenster(self) -> None:
        app = self._app()
        if os.name != "nt":
            # geen Windows: dan hoort er niets geprobeerd te worden
            self.assertEqual(app.webview2(), (False, ""))
            self.assertFalse(app._venster_met_titel("Stemmenkast"))
            self.assertFalse(app._app_venster("http://127.0.0.1:1"))
            return
        # Op Windows: de runtime is er of niet, maar het antwoord moet kloppen.
        # Wat we hier niet doen is _app_venster aanroepen -- dat opent echt een
        # browser, en dat wil je niet in een test.
        aanwezig, versie = app.webview2()
        self.assertIsInstance(aanwezig, bool)
        self.assertIsInstance(versie, str)
        if aanwezig:
            self.assertNotEqual(versie, "", "aanwezig zonder versie is geen antwoord")
        self.assertIsInstance(app._venster_met_titel("Stemmenkast"), bool)

    def test_paginatitel_past_bij_het_venster(self) -> None:
        # De app zoekt zijn app-venster op titel, en die titel komt van de pagina.
        # Verandert iemand die, dan merkt de app niet meer dat het venster dicht
        # gaat en blijft hij draaien.
        app = self._app()
        inhoud = (server.PUBLIC / "index.html").read_text(encoding="utf-8")
        titel = inhoud.split("<title>", 1)[1].split("</title>", 1)[0].strip()
        self.assertTrue(titel.startswith(app.VENSTER_TITEL),
                        f"paginatitel {titel!r} begint niet met {app.VENSTER_TITEL!r}")

    def test_de_volgorde_van_terugvallen_staat_vast(self) -> None:
        bron = (HIER / "windows" / "stemmenkast_app.py").read_text(encoding="utf-8")
        self.assertIn("if _eigen_venster(adres):", bron)
        self.assertIn("if _app_venster(adres):", bron)
        self.assertIn("return _hulpvenster(adres, poort)", bron)


class CudaSplitsTests(unittest.TestCase):
    """De CUDA-bibliotheken apart zetten mag niet van een vaste map uitgaan.

    De eerste poging ging uit van _internal\\nvidia en dat bleek niet te bestaan;
    PyInstaller zet ze per versie ergens anders neer. Zoeken op naam en de plek
    bewaren is de aanpak die daar niet van afhangt.
    """

    @staticmethod
    def _laad():
        import importlib.util
        pad = HIER / "scripts" / "splits-cuda.py"
        spec = importlib.util.spec_from_file_location("splits_cuda", pad)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_herkent_cuda_bibliotheken(self) -> None:
        m = self._laad()
        self.assertTrue(m.is_cuda_dll(Path("cudnn64_9.dll")))
        self.assertTrue(m.is_cuda_dll(Path("cublasLt64_12.dll")))
        self.assertTrue(m.is_cuda_dll(Path("nvJitLink64_12.dll")))
        # en dit hoort in de app te blijven
        self.assertFalse(m.is_cuda_dll(Path("torch_cuda.dll")))
        self.assertFalse(m.is_cuda_dll(Path("libsndfile_x64.dll")))
        self.assertFalse(m.is_cuda_dll(Path("python312.dll")))
        self.assertFalse(m.is_cuda_dll(Path("cudnn.txt")))

    def test_splitsen_bewaart_de_plek(self) -> None:
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            lib = app / "_internal" / "torch" / "lib"
            lib.mkdir(parents=True)
            (lib / "torch_cuda.dll").write_bytes(b"x")
            (lib / "cudnn64_9.dll").write_bytes(b"xx")
            uit = Path(tmp) / "uit"
            self.assertEqual(m.splits(app, uit), 0)
            # de niet-CUDA blijft, de CUDA gaat apart met hetzelfde pad
            self.assertTrue((lib / "torch_cuda.dll").exists())
            self.assertFalse((lib / "cudnn64_9.dll").exists())
            self.assertTrue((uit / "_internal" / "torch" / "lib" / "cudnn64_9.dll").exists())

    def test_niets_gevonden_is_een_fout(self) -> None:
        """Zonder CUDA-bibliotheken zou de app stil op de processor terugvallen."""
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir(parents=True)
            (app / "torch_cuda.dll").write_bytes(b"x")
            self.assertEqual(m.splits(app, Path(tmp) / "uit"), 1)


class VersmalTests(unittest.TestCase):
    """Wat uit de GPU-bundel weggelaten mag worden, mag niets breken.

    Uit de importtabellen van torch_cuda.dll blijkt dat cublas, cublasLt, cudnn,
    cufft, cusolver, cusparse en nvrtc er hard in staan. Wat weg mag is de
    reserveversie van nvrtc en cuSOLVER voor meerdere kaarten. Deze test houdt
    die grens vast: haalt iemand te veel weg, dan valt de app stil terug op de
    processor en dat merk je pas bij de gebruiker.
    """

    @staticmethod
    def _laad():
        import importlib.util
        pad = HIER / "scripts" / "versmal.py"
        spec = importlib.util.spec_from_file_location("versmal", pad)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _bundel(self, map_: Path) -> Path:
        lib = map_ / "_internal" / "torch" / "lib"
        lib.mkdir(parents=True)
        for naam in ("cublas64_13.dll", "cublasLt64_13.dll", "cudnn64_9.dll",
                     "cufft64_12.dll", "cusolver64_12.dll", "cusparse64_12.dll",
                     "nvrtc64_130_0.dll", "torch_cuda.dll", "torch_cpu.dll"):
            (lib / naam).write_bytes(b"0" * 100)
        for naam in ("nvrtc64_130_0.alt.dll", "cusolverMg64_12.dll"):
            (lib / naam).write_bytes(b"0" * 200)
        return lib

    def test_haalt_alleen_het_overtollige_weg(self) -> None:
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._bundel(Path(tmp) / "app")
            self.assertEqual(m.versmal(Path(tmp) / "app"), 0)
            over = {p.name for p in lib.iterdir()}
            self.assertNotIn("nvrtc64_130_0.alt.dll", over)
            self.assertNotIn("cusolverMg64_12.dll", over)
            # de gewone nvrtc moet blijven: die staat hard in torch_cuda.dll
            self.assertIn("nvrtc64_130_0.dll", over)
            for naam in ("cublas64_13.dll", "cudnn64_9.dll", "cusolver64_12.dll",
                         "cusparse64_12.dll", "cufft64_12.dll", "torch_cuda.dll"):
                self.assertIn(naam, over)

    def test_ontbrekende_bibliotheek_is_een_fout(self) -> None:
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._bundel(Path(tmp) / "app")
            (lib / "cublas64_13.dll").unlink()
            self.assertEqual(m.versmal(Path(tmp) / "app"), 1)


class ZipLimietTests(unittest.TestCase):
    """Een release-asset mag niet groter zijn dan 2 GB (GitHub weigert dat).

    Daar liep de eerste GPU-bouw op stuk: de upload klapte pas achteraf op
    'size must be less than 2147483648'. De ZIP-maker meldt het nu zelf.
    """

    @staticmethod
    def _laad():
        import importlib.util
        pad = HIER / "scripts" / "maak-zip.py"
        spec = importlib.util.spec_from_file_location("maak_zip", pad)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _maak_app(self, map_: Path) -> None:
        (map_ / "_internal" / "public").mkdir(parents=True)
        (map_ / "_internal" / "worker").mkdir(parents=True)
        (map_ / "_internal" / "_soundfile_data").mkdir(parents=True)
        (map_ / "Stemmenkast.exe").write_bytes(b"MZ")
        (map_ / "_internal" / "public" / "index.html").write_text("<html>", encoding="utf-8")
        for naam in ("separate.py", "bundel.py", "proef.py", "engines.py", "modellen.py"):
            (map_ / "_internal" / "worker" / naam).write_text("#\n", encoding="utf-8")
        (map_ / "_internal" / "_soundfile_data" / "libsndfile_x64.dll").write_bytes(b"x")

    def test_te_groot_geeft_code_3(self) -> None:
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            self._maak_app(app)
            # de grens tijdelijk heel laag leggen: dan is elke ZIP te groot
            m.LIMIET = 10
            self.assertEqual(m.maak(app, Path(tmp) / "uit.zip", "app"), 3)

    def test_onder_de_grens_is_goed(self) -> None:
        m = self._laad()
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            self._maak_app(app)
            self.assertEqual(m.maak(app, Path(tmp) / "uit.zip", "app"), 0)


class AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.oud = server.WACHTWOORD
        server.WACHTWOORD = "geheim123"

    def tearDown(self) -> None:
        server.WACHTWOORD = self.oud

    def test_upload_zonder_login(self) -> None:
        body, ct = multipart({"bestandsnaam": "a.wav"}, "a.wav", klein_wav())
        status, _, data = json_verzoek("POST", "/api/jobs", body=body,
                                       headers={"Content-Type": ct, "X-Stemmenkast": "1"})
        self.assertEqual(status, 401)

    def test_login_fout_en_goed(self) -> None:
        status, _, _ = json_verzoek("POST", "/api/inloggen",
                                    body=json.dumps({"wachtwoord": "fout"}).encode(),
                                    headers={"Content-Type": "application/json",
                                             "X-Stemmenkast": "1"})
        self.assertEqual(status, 401)

        status, koppen, _ = verzoek("POST", "/api/inloggen",
                                    body=json.dumps({"wachtwoord": "geheim123"}).encode(),
                                    headers={"Content-Type": "application/json",
                                             "X-Stemmenkast": "1"})
        self.assertEqual(status, 200)
        self.assertIn("set-cookie", koppen)
        koek = koppen["set-cookie"].split(";")[0]

        body, ct = multipart({"bestandsnaam": "a.wav"}, "a.wav", klein_wav())
        status, _, _ = json_verzoek("POST", "/api/jobs", body=body,
                                    headers={"Content-Type": ct, "X-Stemmenkast": "1",
                                             "Cookie": koek})
        self.assertEqual(status, 201)

    def test_lezen_blijft_open(self) -> None:
        status, _, _ = verzoek("GET", "/api/jobs")
        self.assertEqual(status, 200)


class PaginaTests(unittest.TestCase):
    def test_inline_script_compileert(self) -> None:
        html = (HIER / "public" / "index.html").read_text(encoding="utf-8")
        blokken = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html)
        self.assertTrue(blokken)
        for i, blok in enumerate(blokken):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
                fh.write(blok)
                pad = fh.name
            try:
                uit = subprocess.run(["node", "--check", pad], capture_output=True, text=True)
                self.assertEqual(uit.returncode, 0, f"scriptblok {i}: {uit.stderr}")
            finally:
                os.unlink(pad)

    def test_geen_dubbele_ids(self) -> None:
        html = (HIER / "public" / "index.html").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', html)
        dubbel = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dubbel, [], f"dubbele ids: {dubbel}")

    def test_scripts_bestaan(self) -> None:
        html = (HIER / "public" / "index.html").read_text(encoding="utf-8")
        for bron in re.findall(r'<script[^>]*\bsrc="([^"]+)"', html):
            self.assertTrue((HIER / "public" / bron.lstrip("/")).is_file(), bron)

    def test_huisstijl_tokens(self) -> None:
        html = (HIER / "public" / "index.html").read_text(encoding="utf-8")
        for token in ("#f4f7fb", "#ffffff", "#e3eaf4", "#0f172a", "#2ea3f2", "#1e73be"):
            self.assertIn(token, html, f"ontbrekende huisstijlkleur {token}")
        self.assertIn("Werdens Media", html)
        self.assertIn("/assets/werdens-media-logo.png", html)
        self.assertTrue((HIER / "public" / "assets" / "werdens-media-logo.png").is_file())

    def test_logo_wordt_geserveerd(self) -> None:
        status, koppen, data = verzoek("GET", "/assets/werdens-media-logo.png")
        self.assertEqual(status, 200)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        status, _, _ = verzoek("GET", "/favicon.png")
        self.assertEqual(status, 200)


class DeployTests(unittest.TestCase):
    def test_install_lijst_bestaat(self) -> None:
        install = HIER / "deploy" / "proxmox" / "install.sh"
        if not install.is_file():
            self.skipTest("geen deploy-kit")
        tekst = install.read_text(encoding="utf-8")
        tekst = tekst.replace("${APP}", "stemmenkast")
        m = re.search(r"FILES=\((.*?)\)", tekst, re.S)
        self.assertIsNotNone(m, "geen FILES=(...) gevonden")
        ruw = m.group(1)
        namen = [n for n in re.findall(r"[\w./-]+", re.sub(r"#.*", "", ruw))]
        self.assertTrue(namen, "lege bestandslijst")
        for naam in namen:
            self.assertNotIn(" ", naam, "bestandsnaam met een spatie")
            self.assertTrue((HIER / naam).is_file(), f"ontbreekt in de repo: {naam}")


if __name__ == "__main__":
    unittest.main()
