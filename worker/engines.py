#!/usr/bin/env python3
"""De scheidingsmotoren van Stemmenkast.

Eén plek waar staat welke motoren er zijn, welke stembanden ze leveren en hoe
zwaar ze zijn. De server leest dit voor de keuzelijst en de stembandnamen, de
werker kiest er zijn model mee. Nieuwe motor toevoegen = hier een blok bij.
"""
from __future__ import annotations

MOTOREN: list[dict] = [
    {
        "id": "demucs",
        "naam": "Demucs",
        "kop": "6 stembanden · snel op CPU",
        "beschrijving": (
            "Het lichte model van Meta AI. Zes stembanden, draait vlot op een "
            "gewone CPU en past in enkele GB's geheugen."
        ),
        "model": "htdemucs_6s",
        "stems": [
            {"slot": "drums", "naam": "Drums"},
            {"slot": "bass", "naam": "Bas"},
            {"slot": "vocals", "naam": "Zang"},
            {"slot": "guitar", "naam": "Gitaar"},
            {"slot": "piano", "naam": "Piano"},
            {"slot": "other", "naam": "Overig"},
        ],
        "licentie": "MIT (Meta AI)",
        "geheugen_mb": 2048,
        "standaard": True,
    },
    {
        "id": "deformer",
        "naam": "DeFormer",
        "kop": "12 stembanden · zwaar",
        "beschrijving": (
            "Het fijnmazige model van Meta FAIR en de Hebrew University. Twaalf "
            "stembanden in één keer, maar het vraagt ruim 8 GB geheugen per "
            "venster en is op een CPU traag."
        ),
        "model": "deformer_s.pt",
        "stems": [
            {"slot": "drums", "naam": "Drums"},
            {"slot": "bass", "naam": "Bas"},
            {"slot": "vocals", "naam": "Zang"},
            {"slot": "piano", "naam": "Piano"},
            {"slot": "ac_guitar", "naam": "Akoestische gitaar"},
            {"slot": "e_guitar", "naam": "Elektrische gitaar"},
            {"slot": "wind", "naam": "Blaasinstrumenten"},
            {"slot": "pitched_perc", "naam": "Gestemd percussie"},
            {"slot": "keys", "naam": "Toetsen"},
            {"slot": "sitar", "naam": "Sitar"},
            {"slot": "sfx", "naam": "Effecten"},
            {"slot": "strings", "naam": "Strijkers"},
        ],
        "licentie": "CC-BY-NC 4.0 (Meta FAIR & Hebrew University)",
        "geheugen_mb": 12288,
        "standaard": False,
    },
]

MOTOR_OP_ID = {m["id"]: m for m in MOTOREN}
STANDAARD_MOTOR = next((m["id"] for m in MOTOREN if m.get("standaard")), MOTOREN[0]["id"])

# Deze stemband staat altijd vooraan: kanaal 1 van de meerkanaals bundel, track 1
# van de Matroska, en het eerste kanaalstreepje in het mengpaneel.
EERSTE = "vocals"


def op_volgorde(stems: list[dict]) -> list[dict]:
    """Zang vooraan, de rest in de aangeleverde volgorde."""
    kop = [s for s in stems if s.get("slot") == EERSTE]
    return kop + [s for s in stems if s.get("slot") != EERSTE]


def motor(motor_id: str | None) -> dict:
    """De motor met dit id, of de standaardmotor."""
    return MOTOR_OP_ID.get((motor_id or "").strip().lower()) or MOTOR_OP_ID[STANDAARD_MOTOR]


def stembanden(motor_id: str | None) -> list[dict]:
    """De stembanden van een motor, in de volgorde waarin ze worden gebruikt."""
    return op_volgorde(list(motor(motor_id)["stems"]))


def naam_van_slot(motor_id: str | None, slot: str) -> str:
    for stem in stembanden(motor_id):
        if stem["slot"] == slot:
            return stem["naam"]
    return slot


if __name__ == "__main__":
    import json
    import sys

    print(json.dumps(MOTOREN, ensure_ascii=False, indent=2))
    sys.exit(0)
