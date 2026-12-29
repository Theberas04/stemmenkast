#!/usr/bin/env python3
"""Schermafbeeldingen van Stemmenkast maken met de Chromium die Hermes al heeft.

    python3 scripts/schiet-schermen.py --basis http://127.0.0.1:8791 --uit docs/img

Start Chromium zelf (met de systeembibliotheken), opent een verse tab, wist de
service-worker-cache en legt per scherm een opname vast.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/tools"))
from cdp import CDP  # noqa: E402

CHROMELIB = os.path.expanduser("~/.local/chromelibs/root/usr/lib/x86_64-linux-gnu")
LIB = os.path.expanduser("~/.local/lib")


def chromium() -> str:
    kandidaten = sorted(glob.glob(os.path.expanduser("~/.hermes/tools/chromium-*/chrome-linux64/chrome")))
    if not kandidaten:
        raise SystemExit("Geen Chromium gevonden in ~/.hermes/tools/")
    return kandidaten[-1]


def start_chromium(profiel: Path) -> int:
    profiel.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join([LIB, CHROMELIB, env.get("LD_LIBRARY_PATH", "")])
    env.setdefault("FONTCONFIG_FILE", os.path.expanduser("~/.local/fontconfig/fonts.conf"))
    subprocess.Popen(
        [chromium(), "--headless=new", "--remote-debugging-port=0",
         f"--user-data-dir={profiel}", "--no-sandbox", "--disable-gpu",
         "--disable-dev-shm-usage", "--hide-scrollbars", "about:blank"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    portbestand = profiel / "DevToolsActivePort"
    for _ in range(100):
        if portbestand.exists():
            return int(portbestand.read_text().splitlines()[0])
        time.sleep(0.2)
    raise SystemExit("Chromium gaf geen debug-poort.")


def nieuwe_tab(poort: int, url: str) -> str:
    verzoek = urllib.request.Request(f"http://127.0.0.1:{poort}/json/new?{url}", method="PUT")
    with urllib.request.urlopen(verzoek, timeout=10) as antwoord:
        import json

        return json.load(antwoord)["webSocketDebuggerUrl"]


def wis_cache(b) -> None:
    b.call("Network.setCacheDisabled", cacheDisabled=True)
    b.js("(async()=>{if(navigator.serviceWorker){const rs=await navigator.serviceWorker.getRegistrations();"
         "for(const r of rs){await r.unregister();}}"
         "if(window.caches){for(const k of await caches.keys()){await caches.delete(k);}}})()")
    b.call("Page.reload", ignoreCache=True)
    b.wacht(1.5)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--basis", default="http://127.0.0.1:8791")
    ap.add_argument("--uit", default="docs/img")
    ap.add_argument("--nummer", type=int, default=1,
                    help="welk nummer het mengpaneel opent (standaard 1)")
    args = ap.parse_args()
    uit = Path(args.uit)
    uit.mkdir(parents=True, exist_ok=True)
    chrome_profiel = Path(tempfile.mkdtemp(prefix="stemmenkast-chroom-"))
    try:
        return _schiet(args, uit, chrome_profiel)
    finally:
        # Een blijvend profiel houdt een oud DevToolsActivePort-bestand vast, en
        # dan verbindt de volgende run met een dode poort ("connection refused").
        shutil.rmtree(chrome_profiel, ignore_errors=True)


def _schiet(args, uit: Path, chrome_profiel: Path) -> int:
    poort = start_chromium(chrome_profiel)
    print("Chromium debug-poort:", poort)
    b = CDP(nieuwe_tab(poort, "about:blank"))

    def meten(breedte: int, hoogte: int, mobiel: bool) -> None:
        b.call("Emulation.setDeviceMetricsOverride", width=breedte, height=hoogte,
               deviceScaleFactor=1, mobile=mobiel)

    def naar(url: str) -> None:
        b.call("Page.navigate", url=url)
        b.wacht(2.0)
        for _ in range(20):
            if b.js("!!document.querySelector('.tabs')"):
                break
            b.wacht(0.4)

    # ---- bureaublad ----
    meten(1440, 900, False)
    naar(args.basis + "/")
    wis_cache(b)
    b.js("toonTab('toevoegen')")
    b.wacht(0.8)
    b.schermafbeelding(str(uit / "01-toevoegen.png"))
    print("geschreven: 01-toevoegen.png")

    # dezelfde vaste volgorde bij de zware motor
    b.js("kiesMotor('deformer')")
    b.wacht(0.6)
    b.js("document.querySelector('#pagina-toevoegen .kaart:last-child').scrollIntoView({block:'end'})")
    b.wacht(0.5)
    b.schermafbeelding(str(uit / "07-stembanden-deformer.png"))
    print("geschreven: 07-stembanden-deformer.png")
    b.js("kiesMotor('demucs'); window.scrollTo(0,0)")
    b.wacht(0.4)

    b.js("toonTab('nummers')")
    b.wacht(1.5)
    b.schermafbeelding(str(uit / "02-nummers.png"))
    print("geschreven: 02-nummers.png")

    b.js("openMixer(" + str(args.nummer) + ")")
    b.wacht(2.5)
    b.js("document.querySelector('.kanalen') && document.querySelector('.kanalen').scrollIntoView({block:'start'}); window.scrollBy(0,-90)")
    b.wacht(1.0)
    fouten = b.js("JSON.stringify(window.__fouten||[])")
    b.schermafbeelding(str(uit / "03-mengpaneel.png"))
    print("geschreven: 03-mengpaneel.png")

    # één kanaal uitvergroot
    b.js("window.scrollTo(0,0); document.querySelector('.kanaal').scrollIntoView({block:'center'})")
    b.wacht(0.6)
    rect = b.js("(()=>{const r=document.querySelector('.kanaal').getBoundingClientRect();"
                "return {x:r.left,y:r.top,width:r.width,height:r.height};})()")
    if rect and rect.get("width"):
        b.schermafbeelding(str(uit / "04-kanaal.png"),
                           clip={"x": rect["x"], "y": rect["y"],
                                 "width": rect["width"], "height": rect["height"], "scale": 2},
                           beyond=True)
        print("geschreven: 04-kanaal.png")

    # ---- telefoon ----
    meten(390, 844, True)
    naar(args.basis + "/")
    b.js("toonTab('nummers')")
    b.wacht(1.2)
    b.schermafbeelding(str(uit / "05-nummers-telefoon.png"))
    print("geschreven: 05-nummers-telefoon.png")

    b.js("openMixer(" + str(args.nummer) + ")")
    b.wacht(2.5)
    b.js("document.querySelector('.kanalen').scrollIntoView({block:'start'}); window.scrollBy(0,-150)")
    b.wacht(0.8)
    b.schermafbeelding(str(uit / "06-mengpaneel-telefoon.png"))
    print("geschreven: 06-mengpaneel-telefoon.png")

    print("Paginamelding:", fouten)
    print("Klaar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
