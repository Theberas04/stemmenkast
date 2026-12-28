#!/usr/bin/env python3
"""Tests voor paden.py: de schakelaar tussen los draaien en de Windows-bundel."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import paden  # noqa: E402
import server  # noqa: E402


class LosTests(unittest.TestCase):
    """Zonder bundel: alles in de projectmap."""

    def test_niet_bevroren(self) -> None:
        self.assertFalse(paden.is_bevroren())

    def test_basis_is_projectmap(self) -> None:
        self.assertEqual(paden.basis_map(), Path(__file__).resolve().parent.parent)

    def test_data_is_projectmap(self) -> None:
        self.assertEqual(paden.data_map(), paden.basis_map())

    def test_werker_gebruikt_omgeving(self) -> None:
        commando = paden.werker_commando("separate.py", ["--engine", "demucs"])
        # de python van de omgeving, of anders de python die ons draait
        naam = Path(commando[0]).stem
        self.assertEqual(naam, "python", commando[0])
        self.assertIn("python", Path(commando[0]).name)
        self.assertEqual(Path(commando[1]).name, "separate.py")
        self.assertEqual(commando[2:], ["--engine", "demucs"])

    def test_werker_zonder_omgeving_valt_terug_op_deze_python(self) -> None:
        bewaar = paden.python_van_omgeving
        paden.python_van_omgeving = lambda: Path(sys.executable)  # type: ignore[assignment]
        try:
            commando = paden.werker_commando("bundel.py", [])
        finally:
            paden.python_van_omgeving = bewaar  # type: ignore[assignment]
        self.assertEqual(commando[0], sys.executable)

    def test_werker_bestand(self) -> None:
        self.assertTrue(paden.werker_bestand("separate.py").exists())

    def test_server_gebruikt_dezelfde_mappen(self) -> None:
        self.assertEqual(server.BASIS, paden.basis_map())
        self.assertEqual(server.PUBLIC, paden.basis_map() / "public")


class BevrorenTests(unittest.TestCase):
    """Nagebootste bundel: _MEIPASS voor de bestanden, LOCALAPPDATA voor de data."""

    def setUp(self) -> None:
        self._bewaar = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA")}
        self._frozen = getattr(sys, "frozen", None)
        self._meipass = getattr(sys, "_MEIPASS", None)
        self._tmp = tempfile.TemporaryDirectory()
        self.meipass = Path(self._tmp.name) / "meipass"
        self.lokaal = Path(self._tmp.name) / "local"
        (self.meipass / "worker").mkdir(parents=True)
        (self.meipass / "public").mkdir(parents=True)
        self.lokaal.mkdir(parents=True)
        sys.frozen = True  # type: ignore[attr-defined]
        sys._MEIPASS = str(self.meipass)  # type: ignore[attr-defined]
        os.environ["LOCALAPPDATA"] = str(self.lokaal)
        os.environ.pop("APPDATA", None)

    def tearDown(self) -> None:
        for sleutel, waarde in self._bewaar.items():
            if waarde is None:
                os.environ.pop(sleutel, None)
            else:
                os.environ[sleutel] = waarde
        for naam, waarde in (("frozen", self._frozen), ("_MEIPASS", self._meipass)):
            if waarde is None:
                if hasattr(sys, naam):
                    delattr(sys, naam)
            else:
                setattr(sys, naam, waarde)
        self._tmp.cleanup()

    def test_bevroren_herkend(self) -> None:
        self.assertTrue(paden.is_bevroren())

    def test_bestanden_uit_de_bundel(self) -> None:
        self.assertEqual(paden.basis_map(), self.meipass)

    def test_gegevens_naar_de_gebruiker(self) -> None:
        # Niet in de bundel schrijven: daar mag Windows niet bij.
        self.assertEqual(paden.data_map(), self.lokaal / "Stemmenkast")

    def test_werker_start_de_app_zelf(self) -> None:
        commando = paden.werker_commando("separate.py", ["--input", "x.wav"])
        self.assertEqual(commando[0], sys.executable)
        self.assertEqual(commando[1:3], ["--werk", "separate.py"])
        self.assertEqual(commando[3:], ["--input", "x.wav"])

    def test_meegeleverd_programma_gevonden(self) -> None:
        exe = self.meipass / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        os.environ["STEMKAST_FFMPEG"] = ""
        self.assertEqual(Path(paden.hulpmiddel("ffmpeg")), exe)

    def test_ontbrekend_programma_is_none(self) -> None:
        self.assertIsNone(paden.hulpmiddel("bestaat-niet-1234"))


class FfmpegTerugvalTests(unittest.TestCase):
    """De Windows-bundel heeft ffmpeg maar geen ffprobe."""

    def test_duur_zonder_ffprobe_crasht_niet(self) -> None:
        bewaar = paden.hulpmiddel
        paden.hulpmiddel = lambda naam: None  # type: ignore[assignment]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                leeg = Path(tmp) / "leeg.txt"
                leeg.write_bytes(b"geen audio")
                duur = server.audio_duur(leeg)
        finally:
            paden.hulpmiddel = bewaar  # type: ignore[assignment]
        self.assertIsInstance(duur, float)

    def test_leeg_bestand_geeft_nul(self) -> None:
        bewaar = paden.hulpmiddel
        paden.hulpmiddel = lambda naam: None  # type: ignore[assignment]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                leeg = Path(tmp) / "leeg.txt"
                leeg.write_bytes(b"geen audio")
                self.assertEqual(server.audio_duur(leeg), 0.0)
        finally:
            paden.hulpmiddel = bewaar  # type: ignore[assignment]

    def test_wav_duur_zonder_ffprobe(self) -> None:
        try:
            import numpy as np
            import soundfile as sf
        except Exception:
            self.skipTest("soundfile of numpy niet aanwezig")
        bewaar = paden.hulpmiddel
        paden.hulpmiddel = lambda naam: None  # type: ignore[assignment]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pad = Path(tmp) / "twee-seconden.wav"
                sf.write(str(pad), np.zeros((88200, 2), dtype="float32"), 44100)
                self.assertAlmostEqual(server.audio_duur(pad), 2.0, places=1)
        finally:
            paden.hulpmiddel = bewaar  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
