<div align="center">

# Stemmenkast

**Scheid elk nummer in twaalf instrumentstembanden — en meng ze in je browser.**

Zelf-gehost, één Python-proces, draait op een Proxmox-container of je eigen machine.

![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)
![Server](https://img.shields.io/badge/server-standaardbibliotheek-2ea3f2)
![Motoren](https://img.shields.io/badge/motoren-Demucs%20(6)%20%2B%20DeFormer%20(12)-1e73be)
![Licentie](https://img.shields.io/badge/licentie-alle%20rechten%20voorbehouden-8695a8)

![Stemmenkast — mengpaneel](docs/img/hero.png)

</div>

## Wat het doet

Stemmenkast laat je een nummer (MP3, WAV, FLAC, OGG, M4A) uploaden en splitst het
in stembanden. Daarna open je een **mengpaneel** waarin je elke stemband apart
kunt beluisteren, dempen, solo zetten en in volume regelen — en alles als FLAC
downloadt, los of als zip.

Er zijn twee motoren, en je kiest er per nummer één:

| Motor | Stembanden | Licentie | Praktijk |
|---|---|---|---|
| **Demucs** (standaard) | 6 — drums, bas, zang, gitaar, piano, overig | MIT | draait vlot op een CPU, ± 2 GB geheugen |
| **DeFormer** | 12 — daarnaast akoestische/elektrische gitaar, blaasinstrumenten, gestemd percussie, toetsen, sitar, effecten, strijkers | CC-BY-NC 4.0 | fijnmaziger, maar zwaar: > 8 GB en traag op CPU |

Alles gebeurt op je eigen machine; er gaat geen audio naar buiten.

| | |
|---|---|
| **Stembanden** | 12, in één keer uit hetzelfde nummer |
| **Draait op** | Debian/Ubuntu, Proxmox-LXC of een gewone machine; **geen videokaart nodig** |
| **Server** | Python-standaardbibliotheek, geen Node, geen Docker, geen nginx |
| **Speler** | echte Web Audio-mixer in de pagina (volume, mute, solo, meters) |
| **Uitvoer** | FLAC per stemband, zip met alle stembanden, een meerkanaals WAV en een container met losse tracks |

### Schermen

| Toevoegen | Mijn nummers | Mengpaneel |
|---|---|---|
| ![Toevoegen](docs/img/01-toevoegen.png) | ![Mijn nummers](docs/img/02-nummers.png) | ![Mengpaneel](docs/img/03-mengpaneel.png) |

Op een telefoon:

| Mijn nummers | Mengpaneel |
|---|---|
| ![Mijn nummers op de telefoon](docs/img/05-nummers-telefoon.png) | ![Mengpaneel op de telefoon](docs/img/06-mengpaneel-telefoon.png) |

Dezelfde vaste volgorde bij de zware motor:

![Stembanden bij DeFormer](docs/img/07-stembanden-deformer.png)

> De schermafbeeldingen komen uit `scripts/schiet-schermen.py`, op demo-nummers
> die met `scripts/seed-demo.py` door de app zelf zijn gescheiden (echte
> Demucs-uitvoer).

## Windows-app (.exe)

Voor een gewone Windows-pc is er een kant-en-klare app: geen Python, geen
installatie, geen container.

**[Stemmenkast-Windows.zip downloaden](https://github.com/Theberas04/stemmenkast/releases/latest/download/Stemmenkast-Windows.zip)**
(± 209 MB: PyTorch voor de processor zit erin)

Er zijn twee versies:

| Bestand | Waarvoor |
|---|---|
| `Stemmenkast-Windows.zip` | rekenen op de processor — kleinste download (± 209 MB) |
| `Stemmenkast-Windows-GPU.zip` | met CUDA 13: gebruikt een **NVIDIA**-grafische kaart als die er is (± 1,94 GB) |

De GPU-versie is één bestand van bijna 2 GB: de CUDA-bibliotheken van NVIDIA
zitten erin. Groter kan GitHub niet uitgeven, dus mocht een volgende
CUDA-versie er niet meer in passen, dan splitst de bouwstraat hem automatisch in
twee delen (dat staat in de bouwlog).

Die 1,94 GB is groot, maar doet hetzelfde nummer in een fractie van de
tijd. Bij DeFormer is dat het verschil tussen uren en minuten: dat model is gemaakt
voor een grafische kaart. Heeft je pc geen NVIDIA-kaart, of een te oud
stuurprogramma, dan rekent de GPU-versie gewoon op de processor — je verliest er
niets mee behalve schijfruimte. De app laat onderaan de pagina zien wat hij
gebruikt, en met `STEMKAST_APPARAAT` (of `--device`) forceer je `cpu`, `cuda` of
`mps`.

Uitpakken en `Stemmenkast.exe` starten. De app opent **een eigen venster** (geen
browser eromheen): dat is WebView2, de engine die ook in Edge zit, maar dan als
onderdeel van de app. Je gegevens komen in `%LOCALAPPDATA%\Stemmenkast` (nummers,
database, modellen en `app.log`).

Onderaan de pagina staat waarop er gerekend wordt, en dat is geen gok: de app
vraagt het bij het starten aan de werker. Staat er dat je grafische kaart niet
gebruikt wordt terwijl je er wel een hebt, dan zegt hij erbij waarom — meestal is
het NVIDIA-stuurprogramma te oud voor de CUDA-versie van deze app.

Dit is dat venster, op een echte Windows-machine tijdens de bouw:

![Het venster van de Windows-app](docs/img/08-windows-app.png)

Wat je moet weten:

* De eerste keer dat je een nummer scheidt, haalt de app het model op. Demucs
  doet dat zelf; DeFormer haalt zijn checkpoint (± 184 MB) bij HuggingFace. Daarna
  is er geen internet meer nodig.
* De app draait op je eigen pc: er gaat niets naar buiten behalve dat ene
  modelbestand.
* Je kunt hem naast de Proxmox-versie gebruiken; het zijn dezelfde bestanden.

De app wordt gebouwd in de bouwstraat (`windows/build_windows.bat`, gestart via
de workflow *Windows build*) en getest op een echte Windows-machine: de zelftest
start de server, haalt de pagina op en laat de gebundelde app in een eigen
proces torch, demucs en deformer laden.

## Installeren op Proxmox (één regel)

Draai dit op je Proxmox-host als root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Theberas04/stemmenkast/main/deploy/proxmox/install.sh)
```

Het script maakt een Debian-container (12 GB geheugen, 20 GB schijf), installeert
FFmpeg en een virtuele omgeving met PyTorch (CPU) en DeFormer, haalt het
model-checkpoint op (± 184 MB) en start de dienst. Daarna open je
`http://<container-ip>/`.

Een eigen container-id meegeven kan ook:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Theberas04/stemmenkast/main/deploy/proxmox/install.sh) 140
```

Bijwerken, na een nieuwe versie:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Theberas04/stemmenkast/main/deploy/proxmox/update-from-github.sh) <ctid>
```

## Handmatig draaien

```bash
git clone https://github.com/Theberas04/stemmenkast.git
cd stemmenkast

python3 -m venv .venv
.venv/bin/pip install numpy soundfile
.venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install demucs                                    # motor 1 (6 stembanden)
.venv/bin/pip install --no-deps "deformer @ git+https://github.com/facebookresearch/DeFormer.git@main"
bash scripts/fetch-model.sh s                                   # alleen voor motor 2 (± 184 MB)

PORT=8787 .venv/bin/python server.py   # of: PORT=80 ...
```

Demucs haalt zijn eigen model (± 80 MB) op bij het eerste gebruik. Het
DeFormer-checkpoint is alleen nodig als je die motor wilt gebruiken.

Open daarna `http://<machine>:8787/`.

## Instellingen

Alles via omgevingsvariabelen (zie `deploy/proxmox/stemmenkast.env`):

| Variabele | Standaard | Betekenis |
|---|---|---|
| `PORT` | `8787` | luisterpoort (de container gebruikt 80) |
| `HOST` | `0.0.0.0` | bindadres |
| `DATA_DIR` | `./media` | nummers + database |
| `STEMKAST_CKPT` | `./models/deformer_s.pt` | pad naar het checkpoint |
| `STEMKAST_PY` | `./.venv/bin/python` | python van de omgeving met torch |
| `STEMKAST_WACHTWOORD` | *(leeg)* | als gezet: toevoegen en verwijderen achter een beheerder |
| `MAX_UPLOAD_MB` | `200` | maximale uploadgrootte |
| `STEMKAST_BUNDEL_VOORAF` | `1` | bundels alvast maken na het scheiden (0 = pas bij het downloaden) |
| `STEMKAST_BUNDEL_CACHE_MB` | `2500` | hoeveel ruimte de klaargezette bundels samen mogen innemen |
| `STEMKAST_APPARAAT` | `auto` | `auto`, `cpu`, `cuda` of `mps` — waarop er gerekend wordt |

## Elke stemband op een eigen kanaal

Naast losse bestanden kun je een nummer in één keer ophalen met alle stembanden
naast elkaar. Dat zit in het mengpaneel, in de balk boven de kanalen:

| Knop | Wat je krijgt |
|---|---|
| **Meerkanaals WAV** | één `.wav` met evenveel kanalen als stembanden, 16-bits PCM (net als de stembanden zelf). Audacity, Reaper, Logic en Audition zetten dit direct als aparte sporen neer. |
| **Losse tracks** | een `.mka` (Matroska) met één **benoemde** audiotrack per stemband, verliesvrij (FLAC). In VLC of mpv kies je per track wat je hoort. |
| **Zip met stembanden** | de losse FLAC-bestanden plus een `LEES-MIJ.txt` met de motor, de licentie en de volgorde. |

### Eén vaste volgorde voor alle motoren

De stembanden staan bij **elke** motor op dezelfde plek, zodat kanaal 4 bij
Demucs hetzelfde instrument is als kanaal 4 bij DeFormer. Zang staat altijd op 1,
`Overig` altijd achteraan:

| # | Stemband | Demucs | DeFormer |
|---|---|---|---|
| 1 | Zang | ✓ | ✓ |
| 2 | Drums | ✓ | ✓ |
| 3 | Bas | ✓ | ✓ |
| 4 | Piano | ✓ | ✓ |
| 5 | Toetsen | — | ✓ |
| 6 | Akoestische gitaar | — | ✓ |
| 7 | Elektrische gitaar | — | ✓ |
| 8 | Gitaar | ✓ | — |
| 9 | Strijkers | — | ✓ |
| 10 | Blaasinstrumenten | — | ✓ |
| 11 | Gestemd percussie | — | ✓ |
| 12 | Sitar | — | ✓ |
| 13 | Effecten | — | ✓ |
| 14 | Overig | ✓ | — |

Levert een motor een stemband niet, dan slaat hij die plek over; de rest schuift
op maar houdt dezelfde onderlinge volgorde. Demucs geeft dus `1 Zang, 2 Drums,
3 Bas, 4 Piano, 5 Gitaar, 6 Overig` — de eerste vier zijn precies dezelfde als
bij DeFormer.

De regel staat op één plek: `worker/engines.py`, `VOLGORDE`. Hij geldt overal —
het mengpaneel (elk kanaalstreepje toont zijn nummer), de meerkanaals WAV, de
Matroska-tracks, de zip en het LEES-MIJ-briefje. Ook nummers die eerder zijn
gescheiden worden bij het tonen én bij het maken van de bundel rechtgezet.

Een stereostemband wordt voor het meerkanaals bestand naar één kanaal gemixt —
"iedere stemband op een apart kanaal" betekent één kanaal per stemband, niet twee.
De losse FLAC-bestanden en de Matroska-tracks blijven wel stereo.

De bundels worden **meteen na het scheiden alvast gemaakt**, dus als je op de knop
drukt begint de download direct. Is een bundel er toch niet (bijvoorbeeld omdat
hij is opgeruimd), dan zegt de knop "Bundel maken…" en begint de download zodra
hij klaar is in plaats van stil te wachten.

Omdat die bundels ruimte kosten (een meerkanaals WAV van vier minuten is ± 127 MB)
worden de oudste opgeruimd zodra ze samen boven de 2,5 GB komen; zo'n bundel wordt
bij een volgend verzoek gewoon opnieuw gemaakt. Met `STEMKAST_BUNDEL_VOORAF=0` zet
je het vooraf bouwen uit en met `STEMKAST_BUNDEL_CACHE_MB` stel je de grens bij.

## Prestaties en geheugen

Gemeten op vier CPU-kernen, float32:

| Motor | Geheugen | Doorvoer |
|---|---|---|
| **Demucs** | ± 2 GB | ± 1,3× sneller dan de muziekduur: 8 s audio in 10 s, dus een nummer van 3 minuten in ± 4 minuten |
| **DeFormer** | **piek boven 8 GB per venster van 4 s** — op een machine met 8 GB beëindigt de kernel het proces | minuten per venster, dus **tientallen minuten per nummer** |

Praktisch: **4 GB is genoeg voor Demucs** (de standaard). Wil je DeFormer
gebruiken, geef de container dan **minimaal 12 GB** (`MEMORY=12288 bash install.sh`)
en reken op een lange wachttijd; op een machine met een videokaart hoort dat
model pas echt thuis.

Voor DeFormer verkleint de app de piek al met `STEMKAST_ZUINIG` (zie
`worker/zuinig.py`): de aandacht en de fusielaag rekenen dan per stukje van de
batch in plaats van alles in één keer. Dat verandert de uitkomst niet, alleen het
geheugengebruik. Lager (2 of 1) is zuiniger, hoger is sneller.

## Hoe het werkt

1. **Uploaden** — de server zet niet-WAV-audio met FFmpeg om naar 44,1 kHz stereo.
2. **Scheiden** — een los worker-proces (`worker/separate.py`) laadt het model van
   de gekozen motor en schrijft de voortgang naar `status.json`; de pagina leest
   dat mee. Welke motoren er zijn en welke stembanden ze leveren staat op één
   plek: `worker/engines.py`.
3. **Bewaren** — elke stemband gaat als FLAC naar schijf; voor de speler wordt
   een MP3-preview gemaakt (een volledig gedecodeerde stemband zou honderden MB's
   in het browsergeheugen kosten).
4. **Mengen** — de pagina speelt de previews via Web Audio, elk door een eigen
   volumeknoop, met mute, solo en niveaumeters.

## Meer dan vier stembanden, en wat er nog meer bestaat

DeFormer is niet het enige systeem dat verder gaat dan de klassieke vier
(drums, bas, zang, overig). Dit is de stand van zaken:

| Project | Stems | Soort | Licentie |
|---|---|---|---|
| **Demucs** (in deze app) | 6 | HTDemucs, de voorloper van DeFormer | MIT |
| **DeFormer** (in deze app) | 12 | band-split + latent, één decoder | CC-BY-NC 4.0 |
| Banquet / query-bandit | stem-agnostisch | query-based, één decoder, 24,9 M params | onderzoekscode |
| GuideSep | vrij (met voorbeeld) | diffusie, instrument-agnostisch | onderzoekscode |
| MGE-LDM | vrij (tekstgestuurd) | latente diffusie | onderzoekscode |
| ACMID | 7 | schonere dataset + modellen | onderzoekscode |
| multitrack-stems | 13 | schakelt vijf modellen, telt op tot de mix | open |
| BS-RoFormer / Mel-Band | 2-6 | beste zangscheiding | gemengd |
| SCNet | 4 | concurrerende architectuur | open |
| Spleeter (Deezer) | 2/4/5 | klassieker | MIT |
| Open-Unmix | 4 | referentie-implementatie | MIT |
| UVR5, audio-separator, MSST-WebUI | 4-6 | gereedschap rond de modellen | MIT/GPL |

Commercieel met veel stembanden: Music.ai (18), Fadr (16), Suno Studio (± 12),
LALAL.AI (10), Moises.

## Licentie en herkomst

De code van Stemmenkast is eigen werk; zie `LICENSE` (alle rechten voorbehouden)
en `ATTRIBUTION.md`. De app **bevat** geen code of gewichten van derden.

- **Demucs** (Meta AI) is MIT: vrij te gebruiken, ook commercieel, met
  naamsvermelding.
- **DeFormer** (Meta FAIR & Hebrew University) is **CC-BY-NC 4.0**:
  niet-commercieel, met naamsvermelding. Bij commercieel gebruik is dat de
  beperkende factor — gebruik dan alleen de Demucs-motor.

## Vormgeving

De pagina volgt de huisstijl van Werdens Media: licht thema, het logo linksboven
met het woordmerk en de tagline, en het blauwe accent. De kleurtokens staan
bovenaan `public/index.html`:

| Token | Waarde |
|---|---|
| achtergrond | `#f4f7fb` |
| kaarten | `#ffffff` |
| lijn | `#e3eaf4` |
| tekst | `#0f172a` |
| accent | `#2ea3f2` |
| diep blauw | `#1e73be` |
| merkgradient | `#5ff0e8 → #2ea3f2 → #1e73be` |

## Ontwikkelen

```bash
python3 -m unittest discover -s test -v        # testreeks
.venv/bin/python scripts/seed-demo.py          # demo-nummers via de API (echte scheiding)
.venv/bin/python scripts/schiet-schermen.py    # schermafbeeldingen naar docs/img
python3 scripts/make-icons.py                  # app-iconen uit het logo
python3 scripts/make-hero.py                   # README-omslagbeeld
```
