#!/usr/bin/env python3
"""Stemmenkast voor Windows: de app in een eigen venster, geen browser eromheen.

Deze module is het toegangspunt van de .exe en doet drie dingen:

* ``Stemmenkast.exe``               -- start de server en toont de app in een
  eigen venster (WebView2); lukt dat niet, dan opent hij de browser;
* ``Stemmenkast.exe --werk <script>``  -- draait een werker in dit proces; de
  server start zijn werkers zo, want in een bundel is er geen aparte python;
* ``Stemmenkast.exe --selftest <rapport>`` -- controleert de gebundelde app en
  schrijft de uitslag weg (gebruikt door de bouwstraat).

De gegevens (nummers, database, modellen) komen in ``%LOCALAPPDATA%\\Stemmenkast``;
de programmabestanden zitten in de bundel. Zie paden.py.
"""
from __future__ import annotations

import json
import os
import runpy
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

APP_NAAM = "Stemmenkast"
VENSTER_TITEL = "Stemmenkast"


# ---------------------------------------------------------------------------
# Omgeving
# ---------------------------------------------------------------------------
def _schone_stromen() -> None:
    """Een --windowed exe heeft geen console; print() mag niet crashen."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _paden():
    """paden.py, of we nu uit de broncode of uit de bundel draaien."""
    if not getattr(sys, "frozen", False):
        bron = Path(__file__).resolve().parent.parent
        if str(bron) not in sys.path:
            sys.path.insert(0, str(bron))
    import paden  # noqa: PLC0415

    return paden


PADEN = _paden()


def log(tekst: str) -> None:
    """Regel naar het logbestand én, als er een console is, naar het scherm."""
    regel = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {tekst}"
    try:
        doel = PADEN.data_map() / "app.log"
        doel.parent.mkdir(parents=True, exist_ok=True)
        with open(doel, "a", encoding="utf-8") as uit:
            uit.write(regel + "\n")
    except OSError:
        pass
    try:
        if sys.stdout is not None:
            print(regel, flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Werker in dit proces
# ---------------------------------------------------------------------------
def draai_werker(rest: list[str]) -> int:
    """Draai een werkerscript in dit proces (de server start ons zo)."""
    if not rest:
        log("--werk zonder scriptnaam")
        return 2
    script, *argumenten = rest
    pad = PADEN.werker_bestand(script)
    if not pad.exists():
        log(f"werkerscript niet gevonden: {pad}")
        return 2
    sys.argv = [str(pad), *argumenten]
    _schone_stromen()
    try:
        runpy.run_path(str(pad), run_name="__main__")
    except SystemExit as uit:
        return int(uit.code or 0)
    except Exception:
        traceback.print_exc()
        return 1
    return 0


# ---------------------------------------------------------------------------
# Server starten
# ---------------------------------------------------------------------------
def vrije_poort() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_server(poort: int) -> threading.Thread:
    """Zet de omgeving goed en start de server in een draad."""
    os.environ["HOST"] = "127.0.0.1"
    os.environ["PORT"] = str(poort)
    os.environ.setdefault("DATA_DIR", str(PADEN.data_map() / "media"))
    import server  # noqa: PLC0415

    draad = threading.Thread(target=server.main, name="stemmenkast", daemon=True)
    draad.start()
    return draad


def wacht_op_server(poort: int, seconden: float = 30.0) -> bool:
    """Wacht tot de server antwoordt op /api/stems."""
    adres = f"http://127.0.0.1:{poort}/api/stems"
    einde = time.time() + seconden
    while time.time() < einde:
        try:
            with urllib.request.urlopen(adres, timeout=2) as antwoord:  # noqa: S310
                json.loads(antwoord.read().decode("utf-8"))
                return True
        except Exception:
            time.sleep(0.3)
    return False


def haal_json(poort: int, pad: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{poort}{pad}", timeout=3) as antwoord:  # noqa: S310
            return json.loads(antwoord.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError):
        return None


# ---------------------------------------------------------------------------
# Venster
# ---------------------------------------------------------------------------
def _melding(titel: str, tekst: str) -> None:
    """Klein foutvenster; valt terug op het logbestand als tkinter niet kan."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        wortel = tk.Tk()
        wortel.withdraw()
        messagebox.showerror(titel, tekst)
        wortel.destroy()
    except Exception:
        log(f"{titel}: {tekst}")


def _eigen_venster(adres: str) -> bool:
    """De app in een eigen venster, zonder browser eromheen.

    Op Windows is dat WebView2 (de engine van Edge, maar als onderdeel van de
    app): geen adresbalk, geen tabbladen, geen Chrome die op de voorgrond komt.
    Lukt het niet -- geen WebView2 op deze pc, of pywebview niet meegebundeld --
    dan geven we False terug en opent de aanroeper de browser, zodat je nooit met
    een leeg scherm zit.
    """
    if os.environ.get("STEMKAST_EIGEN_VENSTER", "1").strip().lower() in ("0", "nee", "false"):
        log("eigen venster staat uit (STEMKAST_EIGEN_VENSTER)")
        return False
    aanwezig, versie = webview2()
    log(f"WebView2-runtime: {'aanwezig ' + versie if aanwezig else 'niet gevonden'}")
    try:
        import webview  # noqa: PLC0415
    except Exception as fout:
        log(f"pywebview niet beschikbaar: {type(fout).__name__}: {fout}")
        return False
    try:
        webview.create_window(VENSTER_TITEL, adres, width=1200, height=820,
                              min_size=(760, 560), text_select=True)
        # webview.start() blokkeert tot het venster dichtgaat: sluiten is dus
        # meteen stoppen, precies wat je van een app verwacht.
        webview.start()
        log("venster gesloten")
        return True
    except Exception as fout:
        log(f"eigen venster mislukt: {type(fout).__name__}: {fout}")
        return False


# ---------------------------------------------------------------------------
# Terugval: de browser als app-venster
# ---------------------------------------------------------------------------
def webview2() -> tuple[bool, str]:
    """Is de WebView2-runtime van Microsoft er, en welke versie?

    pywebview gebruikt die op Windows voor het eigen venster. Zonder de runtime
    kan dat venster niet openen, hoe goed pywebview ook meegebundeld is -- en dan
    belandt de gebruiker in een browser, precies wat we niet willen. Vandaar dat
    we het hier kunnen navragen in plaats van te gokken.
    """
    if os.name != "nt":
        return False, ""
    try:
        import winreg  # noqa: PLC0415
    except ImportError:
        return False, ""
    sleutels = (
        r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"
        r"\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        r"SOFTWARE\Microsoft\EdgeUpdate\Clients"
        r"\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    )
    for stam in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for sleutel in sleutels:
            try:
                with winreg.OpenKey(stam, sleutel) as sleutelhanger:
                    versie, _ = winreg.QueryValueEx(sleutelhanger, "pv")
            except OSError:
                continue
            if versie and str(versie) != "0.0.0.0":
                return True, str(versie)
    return False, ""


def _browser_paden() -> list[Path]:
    """Waar Edge en Chrome staan, als ze er zijn. Edge is er op elke Windows-pc."""
    mappen = [os.environ.get("ProgramFiles", r"C:\Program Files"),
              os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
              os.environ.get("LOCALAPPDATA", "")]
    kandidaten: list[Path] = []
    for map_ in mappen:
        if not map_:
            continue
        kandidaten += [
            Path(map_) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(map_) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
    return [pad for pad in kandidaten if pad.exists()]


def _venster_met_titel(begin: str) -> bool:
    """Staat er een zichtbaar venster waarvan de titel zo begint?

    Alleen op Windows en met de systeembestanden zelf: we hebben geen zin om
    hiervoor nog een pakket mee te bundelen.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        gevonden = ctypes.c_bool(False)

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def bezoek(venster, _gegevens):
            if not user32.IsWindowVisible(venster):
                return True
            lengte = user32.GetWindowTextLengthW(venster)
            if lengte <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(lengte + 1)
            user32.GetWindowTextW(venster, buffer, lengte + 1)
            if buffer.value.strip().startswith(begin):
                gevonden.value = True
                return False
            return True

        user32.EnumWindows(bezoek, 0)
        return bool(gevonden.value)
    except Exception as fout:
        log(f"venster zoeken mislukt: {type(fout).__name__}: {fout}")
        return False


def _app_venster(adres: str, wacht: float = 30.0) -> bool:
    """Open de app als venster van Edge of Chrome: geen tabbladen, geen adresbalk.

    Dit is de tussenstap voor pc's waar het eigen venster niet lukt (meestal
    omdat de WebView2-runtime ontbreekt). Edge staat op elke Windows-pc, dus dit
    werkt vrijwel overal, en het ziet uit als een programma in plaats van als een
    tabblad. Lukt het niet, dan geven we False terug en volgt de browser.
    """
    if os.name != "nt":
        return False
    if os.environ.get("STEMKAST_APP_VENSTER", "1").strip().lower() in ("0", "nee", "false"):
        log("app-venster staat uit (STEMKAST_APP_VENSTER)")
        return False
    for pad in _browser_paden():
        try:
            subprocess.Popen([str(pad), f"--app={adres}", "--window-size=1200,830"],
                             close_fds=True)
        except OSError as fout:
            log(f"{pad.name} starten mislukt: {fout}")
            continue
        log(f"app-venster gestart met {pad.name}")
        # Het venster is van de browser, niet van ons. Blijf dus kijken of het er
        # is: zonder deze controle zou de app meteen stoppen en keek de gebruiker
        # tegen een dode pagina aan.
        einde = time.time() + wacht
        while time.time() < einde:
            if _venster_met_titel(VENSTER_TITEL):
                return _blijf_bij_venster()
        log("geen app-venster gezien; ik val terug op de browser")
        return False
    return False


def _blijf_bij_venster() -> bool:
    """Blijf draaien zolang het app-venster open is."""
    gezien = False
    while True:
        if _venster_met_titel(VENSTER_TITEL):
            gezien = True
        elif gezien:
            log("app-venster gesloten")
            return True
        time.sleep(1.0)


def _hulpvenster(adres: str, poort: int) -> int:
    """Noodoplossing: een klein venster dat de browser opent en de voortgang toont."""
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title(VENSTER_TITEL)
    scherm_breed, scherm_hoog = root.winfo_screenwidth(), root.winfo_screenheight()
    breed = min(560, max(420, scherm_breed - 80))
    hoog = min(360, max(300, scherm_hoog - 120))
    root.geometry(f"{breed}x{hoog}+{(scherm_breed - breed) // 2}+{max(20, (scherm_hoog - hoog) // 3)}")
    root.minsize(420, 300)

    kader = tk.Frame(root, padx=20, pady=18)
    kader.pack(fill="both", expand=True)
    kader.pack_propagate(False)

    tk.Label(kader, text=VENSTER_TITEL, font=("Segoe UI", 17, "bold")).pack(anchor="w")
    uitleg = tk.Label(
        kader, justify="left", wraplength=breed - 60, fg="#44536b",
        text=("Deze pc kon geen eigen venster openen (meestal ontbreekt WebView2), "
              "dus draait de app nu in je browser. Laat dit venster openstaan "
              "zolang je hem gebruikt."))
    uitleg.pack(anchor="w", pady=(6, 14))

    status = tk.Label(kader, text="Bezig met starten…", justify="left",
                      wraplength=breed - 60, font=("Segoe UI", 10, "bold"))
    status.pack(anchor="w")

    detail = tk.Label(kader, text="", justify="left", wraplength=breed - 60, fg="#44536b")
    detail.pack(anchor="w", pady=(4, 14))

    knoppen = tk.Frame(kader)
    knoppen.pack(anchor="w", pady=(2, 10))
    open_knop = tk.Button(knoppen, text="Open de app in je browser", width=26,
                          state="disabled", command=lambda: _open_browser(adres))
    open_knop.grid(row=0, column=0, padx=(0, 8))
    tk.Button(knoppen, text="Map met nummers", width=16,
              command=lambda: _open_map()).grid(row=0, column=1, padx=(0, 8))
    tk.Button(knoppen, text="Stoppen", width=12,
              command=lambda: (_stop(root))).grid(row=0, column=2)

    voet = tk.Label(
        kader, justify="left", wraplength=breed - 60, fg="#6b7c93", font=("Segoe UI", 9),
        text=("De eerste keer dat je een nummer scheidt, haalt de app het model op "
              "(Demucs automatisch; DeFormer zo'n 184 MB). Dat gebeurt één keer."))
    voet.pack(anchor="w", side="bottom")

    def tik() -> None:
        gegevens = haal_json(poort, "/api/jobs")
        if gegevens:
            jobs = gegevens.get("jobs") or []
            if jobs:
                nieuwste = jobs[0]
                melding = nieuwste.get("melding") or nieuwste.get("status") or ""
                procent = nieuwste.get("procent")
                detail.config(text=f"Nummer {nieuwste.get('id')}: {nieuwste.get('titel') or ''} — "
                                   f"{melding}" + (f" ({procent}%)" if procent is not None else ""))
        root.after(2000, tik)

    status.config(text=f"De app draait op {adres}", fg="#1c7a4a")
    open_knop.config(state="normal")
    _open_browser(adres)
    root.after(2000, tik)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0


def _open_browser(url: str) -> None:
    # In de bouwstraat zetten we dit uit: daar is geen echte browser, en het
    # welkomstscherm van Edge zou de schermafbeelding overschrijven.
    if os.environ.get("STEMKAST_OPEN_BROWSER", "1").strip().lower() in ("0", "nee", "false"):
        return
    import webbrowser

    webbrowser.open(url)


def _open_map() -> None:
    doel = PADEN.data_map() / "media"
    doel.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(doel))  # type: ignore[attr-defined]
    except Exception as fout:
        _melding(VENSTER_TITEL, f"De map staat op:\n{doel}\n\n({fout})")


def launcher() -> int:
    """Start de server en toon de app in een eigen venster."""
    poort = int(os.environ.get("STEMKAST_POORT") or 0) or vrije_poort()
    adres = f"http://127.0.0.1:{poort}"
    log(f"{APP_NAAM} gestart (bevroren={PADEN.is_bevroren()}, data={PADEN.data_map()})")

    try:
        start_server(poort)
    except Exception as fout:
        _melding(VENSTER_TITEL, f"De app kon niet starten:\n{fout}\n\n"
                                f"Logbestand: {PADEN.data_map() / 'app.log'}")
        return 1
    if not wacht_op_server(poort, 60):
        _melding(VENSTER_TITEL, "De server antwoordde niet binnen een minuut.\n\n"
                                f"Logbestand: {PADEN.data_map() / 'app.log'}")
        return 1
    log(f"server draait op {adres}")

    if _eigen_venster(adres):
        return 0
    log("eigen venster niet gelukt; ik probeer de browser als app-venster")
    if _app_venster(adres):
        return 0
    log("ook het app-venster niet gelukt; ik val terug op een gewoon tabblad")
    return _hulpvenster(adres, poort)


def _stop(root) -> None:  # pragma: no cover - venster
    try:
        root.destroy()
    finally:
        os._exit(0)


# ---------------------------------------------------------------------------
# Zelftest
# ---------------------------------------------------------------------------
class Rapport:
    """Schrijft de uitslag stap voor stap weg -- een crash laat de laatste stap staan."""

    def __init__(self, pad: Path) -> None:
        self.pad = pad
        self.gegevens: dict = {"ok": False, "stappen": [], "fouten": {}, "bijgewerkt": time.time()}
        self.schrijf()

    def schrijf(self) -> None:
        self.gegevens["bijgewerkt"] = time.time()
        try:
            self.pad.write_text(json.dumps(self.gegevens, indent=2, ensure_ascii=False),
                                encoding="utf-8")
        except OSError:
            pass

    def stap(self, naam: str) -> None:
        # vóór de stap schrijven, niet erna: dan heet de laatste regel de stap
        # die klapte in plaats van de laatste die goed ging.
        self.gegevens["stappen"].append(naam)
        self.schrijf()

    def fout(self, sleutel: str, tekst: str) -> None:
        self.gegevens["fouten"][sleutel] = tekst
        self.schrijf()

    def klaar(self, ok: bool, **extra) -> None:
        self.gegevens.update(extra)
        self.gegevens["ok"] = ok
        self.schrijf()


def selftest(rapport_pad: Path) -> int:
    rapport = Rapport(rapport_pad)
    code = {"waarde": 1}

    def noodrem() -> None:
        time.sleep(600)
        rapport.fout("timeout", "de zelftest liep vast")
        os._exit(3)

    threading.Thread(target=noodrem, name="noodrem", daemon=True).start()

    try:
        rapport.stap("paden")
        ontbreekt = [str(p) for p in (PADEN.basis_map() / "public" / "index.html",
                                      PADEN.werker_bestand("separate.py"),
                                      PADEN.werker_bestand("bundel.py"),
                                      PADEN.werker_bestand("proef.py"))
                     if not p.exists()]
        if ontbreekt:
            rapport.fout("paden", "ontbreekt: " + ", ".join(ontbreekt))
            rapport.klaar(False)
            return 1
        rapport.klaar(False, basis=str(PADEN.basis_map()), data=str(PADEN.data_map()))

        rapport.stap("ffmpeg")
        ffmpeg = PADEN.hulpmiddel("ffmpeg")
        if not ffmpeg:
            rapport.fout("ffmpeg", "ffmpeg niet gevonden in de bundel")
            rapport.klaar(False)
            return 1
        uit = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=60)
        rapport.klaar(False, ffmpeg=ffmpeg,
                      ffmpeg_versie=(uit.stdout or "").splitlines()[0] if uit.stdout else "")
        if uit.returncode != 0:
            rapport.fout("ffmpeg", f"ffmpeg -version gaf code {uit.returncode}")
            rapport.klaar(False)
            return 1

        rapport.stap("server")
        poort = vrije_poort()
        start_server(poort)
        if not wacht_op_server(poort, 60):
            rapport.fout("server", "de server antwoordde niet op /api/stems")
            rapport.klaar(False)
            return 1
        soorten = haal_json(poort, "/api/stems") or {}
        motoren = {m["id"]: m for m in soorten.get("motoren") or []}
        if not motoren.get("demucs") or not motoren.get("deformer"):
            rapport.fout("server", f"motoren ontbreken: {sorted(motoren)}")
            rapport.klaar(False)
            return 1
        if len(soorten.get("stems") or []) != 6:
            rapport.fout("server", f"stembanden: {len(soorten.get('stems') or [])}, verwacht 6")
            rapport.klaar(False)
            return 1
        if (soorten.get("stems") or [{}])[0].get("slot") != "vocals":
            rapport.fout("server", "de eerste stemband is niet de zang")
            rapport.klaar(False)
            return 1
        pagina = haal_json(poort, "/api/jobs")
        if pagina is None:
            rapport.fout("server", "/api/jobs antwoordde niet")
            rapport.klaar(False)
            return 1
        rapport.klaar(False, versie=soorten.get("versie"), poort=poort)

        rapport.stap("werker")
        # De app is zijn eigen werker: dit bewijst dat --werk werkt. In de
        # broncode pakt werker_commando de python van de omgeving.
        proef = subprocess.run(PADEN.werker_commando("bundel.py", ["--help"]),
                               capture_output=True, text=True, timeout=120)
        rapport.klaar(False, werker_code=proef.returncode)
        if proef.returncode != 0:
            rapport.fout("werker", f"--werk bundel.py gaf code {proef.returncode}: "
                                   f"{(proef.stderr or proef.stdout or '')[-400:]}")
            rapport.klaar(False)
            return 1

        rapport.stap("stack")
        proef_pad = PADEN.data_map() / "selftest-versies.json"
        proef_pad.unlink(missing_ok=True)
        zwaar = subprocess.run(PADEN.werker_commando("proef.py", ["--out", str(proef_pad)]),
                               capture_output=True, text=True, timeout=300)
        versies: dict = {}
        if proef_pad.exists():
            try:
                versies = json.loads(proef_pad.read_text(encoding="utf-8"))
            except ValueError:
                versies = {}
        rapport.klaar(False, versies=versies, stack_code=zwaar.returncode)
        if zwaar.returncode != 0 or not versies:
            rapport.fout("stack", f"proef.py gaf code {zwaar.returncode}: "
                                  f"{(zwaar.stderr or zwaar.stdout or '')[-400:]}")
            rapport.klaar(False)
            return 1
        for naam in ("torch", "demucs", "deformer", "soundfile", "numpy", "ffmpeg"):
            waarde = str(versies.get(naam) or "")
            if not waarde or waarde.startswith("FOUT") or waarde == "NIET GEVONDEN":
                rapport.fout("stack", f"{naam}: {waarde or 'ontbreekt'}")
                rapport.klaar(False)
                return 1

        rapport.stap("venster")
        # De app hoort een eigen venster te openen (WebView2), niet de browser.
        # Lukt dat niet, dan valt hij terug op Edge/Chrome als app-venster -- maar
        # dan willen we dat hier weten, niet pas bij de gebruiker.
        aanwezig, versie = webview2()
        browsers = [str(pad) for pad in _browser_paden()]
        rapport.klaar(False, webview2_runtime=f"{aanwezig} {versie}".strip(),
                      browsers=browsers)
        try:
            import webview  # noqa: PLC0415
            import webview.platforms.winforms  # noqa: F401,PLC0415

            rapport.klaar(False, webview=str(getattr(webview, "__version__", "?")))
        except Exception as fout:
            rapport.fout("venster", f"pywebview (of pythonnet) niet meegebundeld: "
                                    f"{type(fout).__name__}: {fout}")
            rapport.klaar(False)
            return 1

        rapport.stap("klaar")
        rapport.klaar(True)
        code["waarde"] = 0
    except Exception as fout:
        rapport.fout("uitzondering", "".join(
            traceback.format_exception_only(type(fout), fout)).strip())
        rapport.klaar(False)
    return code["waarde"]


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    _schone_stromen()
    argumenten = list(sys.argv[1:] if argv is None else argv)
    if argumenten and argumenten[0] == "--werk":
        return draai_werker(argumenten[1:])
    if argumenten and argumenten[0] == "--selftest":
        if len(argumenten) < 2:
            log("--selftest vraagt een rapportpad")
            return 2
        return selftest(Path(argumenten[1]))
    return launcher()


if __name__ == "__main__":
    code = main()
    # os._exit: een bevroren venster-app kan blijven hangen bij het afsluiten van
    # de interpreter, en dan lijkt een geslaagde test op een vastgelopen bouw.
    os._exit(code)
