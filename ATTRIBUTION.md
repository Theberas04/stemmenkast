# Naamsvermelding

Stemmenkast is eigen werk. De app bevat **geen** code of modelgewichten van
derden; de scheiding gebeurt via een extern model dat op de machine zelf wordt
geinstalleerd. Hieronder staan de onderdelen die de app gebruikt, met hun
licentie.

## Het scheidingsmodel DeFormer

- **Wat:** `DeFormer: Latent-Based Music Source Separation Beyond Four Stems`,
  Or Tal en Yossi Adi, ICLR 2027. Code en checkpoints van Meta FAIR en de
  Hebrew University of Jerusalem.
- **Code:** https://github.com/facebookresearch/DeFormer
- **Gewichten:** https://huggingface.co/facebook/DeFormer
- **Licentie:** **CC-BY-NC 4.0** -- Naamsvermelding, NietCommercieel.
  Het model en de gewichten mogen **niet commercieel** worden gebruikt en
  vereisen naamsvermelding. Stemmenkast haalt het model op als losse
  afhankelijkheid (`pip install` van de repo + `scripts/fetch-model.sh`); de
  gewichten zitten niet in deze repository.
- **Publicatie:** https://arxiv.org/abs/2612.27220

De twaalf stembanden die het model levert, in uitvoervolgorde:
`drums, bass, vocals, piano, ac_guitar, e_guitar, wind, pitched_perc, keys,
sitar, sfx, strings`.

## Het scheidingsmodel Demucs

- **Wat:** `Hybrid Transformers for Music Source Separation` (HTDemucs), Meta AI.
  Stemmenkast gebruikt de variant `htdemucs_6s`.
- **Code:** https://github.com/facebookresearch/demucs
- **Licentie:** **MIT** -- vrij te gebruiken, ook commercieel, met
  naamsvermelding.
- **Stembanden:** `drums, bass, vocals, guitar, piano, other`.

## Overige onderdelen

- **PyTorch + torchaudio** (BSD-3-Clause) -- draaien de inferentie.
- **soundfile / libsndfile** (BSD-3-Clause / LGPL-2.1) -- lezen en schrijven van
  de audiobestanden.
- **FFmpeg** (LGPL/GPL, afhankelijk van de build) -- omzetten van uploads en
  maken van de MP3-previews.
- **Node.js** is niet nodig; de webserver gebruikt alleen de Python-standaard-
  bibliotheek.

Als je dit commercieel wilt gebruiken, is het CC-BY-NC-model van DeFormer de
beperkende factor: dat mag niet, tenzij je een andere (commercieel gelicentieerde)
scheidingsmotor aansluit.
