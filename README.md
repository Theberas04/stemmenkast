<div align="center">

# Stemmenkast

**Scheid elk nummer in twaalf instrumentstembanden — en meng ze in je browser.**

Zelf-gehost, één Python-proces, draait op een Proxmox-container of je eigen machine.

![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)
![Server](https://img.shields.io/badge/server-standaardbibliotheek-4ea1ff)
![Model](https://img.shields.io/badge/model-DeFormer%20(12%20stems)-ff6b9d)
![Licentie](https://img.shields.io/badge/licentie-alle%20rechten%20voorbehouden-6b7889)

![Stemmenkast — mengpaneel](docs/img/hero.png)

</div>

## Wat het doet

Stemmenkast laat je een nummer (MP3, WAV, FLAC, OGG, M4A) uploaden en splitst het
in **twaalf stembanden**: drums, bas, zang, piano, akoestische gitaar, elektrische
gitaar, blaasinstrumenten, gestemd percussie, toetsen, sitar, effecten en
strijkers. Daarna open je een **mengpaneel** waarin je elke stemband apart kunt
beluisteren, dempen, solo zetten en in volume regelen — en alles als FLAC
downloadt, los of als zip.

De scheiding gebeurt volledig op je eigen machine met
[DeFormer](https://github.com/facebookresearch/DeFormer) (Meta FAIR & Hebrew
University), het eerste open model dat meer dan de gebruikelijke vier stembanden
levert.

| | |
|---|---|
| **Stembanden** | 12, in één keer uit hetzelfde nummer |
| **Draait op** | Debian/Ubuntu, Proxmox-LXC of een gewone machine; **geen videokaart nodig** |
| **Server** | Python-standaardbibliotheek, geen Node, geen Docker, geen nginx |
| **Speler** | echte Web Audio-mixer in de pagina (volume, mute, solo, meters) |
| **Uitvoer** | FLAC (verliesvrij) per stemband + zip van alle twaalf |

### Schermen

| Toevoegen | Mijn nummers | Mengpaneel |
|---|---|---|
| ![Toevoegen](docs/img/01-toevoegen.png) | ![Mijn nummers](docs/img/02-nummers.png) | ![Mengpaneel](docs/img/03-mengpaneel.png) |

Op een telefoon:

| Mijn nummers | Mengpaneel |
|---|---|
| ![Mijn nummers op de telefoon](docs/img/05-nummers-telefoon.png) | ![Mengpaneel op de telefoon](docs/img/06-mengpaneel-telefoon.png) |

> De schermafbeeldingen komen uit `scripts/schiet-schermen.py`. De stembanden in
> die opnamen zijn **voorbeeldstembanden** (`scripts/seed-voorbeeld.py`), gemaakt
> op een machine waarop het model niet in het geheugen paste — niet de uitvoer
> van DeFormer zelf.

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
.venv/bin/pip install --no-deps "deformer @ git+https://github.com/facebookresearch/DeFormer.git@main"

bash scripts/fetch-model.sh s          # checkpoint ophalen (± 184 MB)
PORT=8787 .venv/bin/python server.py   # of: PORT=80 ...
```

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

## Prestaties en geheugen — lees dit voor je begint

DeFormer is een zwaar model. Het is ontwikkeld voor NVIDIA H100's (bf16, 80 GB
geheugen) en scheidt in één keer twaalf stromen, wat de tussenstappen twaalfvoudig
vergroot. Op een CPU in float32 betekent dat:

| | Gemeten |
|---|---|
| Model in het geheugen | ± 580 MB (DeFormer-S, 46 M parameters) |
| Eén venster van 4 seconden, CPU | **piek boven 8 GB**; op een machine met 8 GB wordt het proces door de kernel beeindigd |
| Doorvoer | zwaar: reken op minuten per venster, dus **tientallen minuten per nummer** op CPU |

Praktisch betekent dat: geef de container **minimaal 12 GB geheugen**, en reken
voor een gewoon nummer van drie minuten op een lange wachttijd. Wil je het
vlot, dan hoort DeFormer op een machine met een videokaart.

De app verkleint de piek al met `STEMKAST_ZUINIG` (zie `worker/zuinig.py`): de
aandacht en de fusielaag rekenen dan per stukje van de batch in plaats van alles
in een keer. Dat verandert de uitkomst niet, alleen het geheugengebruik. Zet de
waarde lager (2 of 1) op een krappe machine; hoger is sneller.

## Hoe het werkt

1. **Uploaden** — de server zet niet-WAV-audio met FFmpeg om naar 44,1 kHz stereo.
2. **Scheiden** — een los worker-proces (`worker/separate.py`) laadt het model en
   verwerkt het nummer in vensters van 4 seconden met overlap-add. De voortgang
   staat in de pagina.
3. **Bewaren** — elke stemband gaat als FLAC naar schijf; voor de speler wordt
   een MP3-preview gemaakt (een volledig gedecodeerde stemband zou honderden MB's
   in het browsergeheugen kosten).
4. **Mengen** — de pagina speelt de twaalf previews via Web Audio, elk door een
   eigen volumeknoop, met mute, solo en niveaumeters.

## Twaalf stembanden, en wat er nog meer bestaat

DeFormer is niet het enige systeem dat verder gaat dan de klassieke vier
(drums, bas, zang, overig). Dit is de stand van zaken, met per project of het de
afgelopen jaren dezelfde richting op ging:

| Project | Stems | Soort | Licentie |
|---|---|---|---|
| **DeFormer** (dit project) | 12 | band-split + latent, één decoder | CC-BY-NC 4.0 |
| Banquet / query-bandit | stem-agnostisch | query-based, één decoder, 24,9 M params | onderzoekscode |
| GuideSep | vrij (met voorbeeld) | diffusie, instrument-agnostisch | onderzoekscode |
| MGE-LDM | vrij (tekstgestuurd) | latente diffusie | onderzoekscode |
| ACMID | 7 | schonere dataset + modellen | onderzoekscode |
| multitrack-stems | 13 | schakelt vijf modellen, telt op tot de mix | open |
| Demucs (Meta) | 4 of 6 | HTDemucs, de voorloper van DeFormer | MIT |
| BS-RoFormer / Mel-Band | 2-6 | beste zangscheiding | gemengd |
| SCNet | 4 | concurrerende architectuur | open |
| Spleeter (Deezer) | 2/4/5 | klassieker | MIT |
| Open-Unmix | 4 | referentie-implementatie | MIT |
| UVR5, audio-separator, MSST-WebUI | 4-6 | gereedschap rond de modellen | MIT/GPL |

Commercieel met veel stembanden: Music.ai (18), Fadr (16), Suno Studio (± 12),
LALAL.AI (10), Moises.

## Licentie en herkomst

De code van Stemmenkast is eigen werk; zie `LICENSE` (alle rechten voorbehouden)
en `ATTRIBUTION.md`. De app **bevat** geen code of gewichten van derden. Het
model DeFormer is **CC-BY-NC 4.0**: niet-commercieel gebruik, met
naamsvermelding. Bij commercieel gebruik is dat de beperkende factor.

## Ontwikkelen

```bash
python3 -m unittest discover -s test -v        # testreeks
python3 scripts/seed-demo.py                   # demo-nummers via de API
python3 scripts/make-icons.py                  # app-iconen
```
