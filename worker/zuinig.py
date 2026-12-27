#!/usr/bin/env python3
"""Zuinige modus: DeFormer op een machine met weinig geheugen.

DeFormer zet bij het scheiden alle twaalf slotstromen in een keer door de
aandacht en de decoder. Op een CPU met float32 betekent dat pieken van vele
gigabytes per venster van 4 seconden -- op een machine met 8 GB loopt het
proces dan tegen de geheugenlimiet.

Deze module verkleint de piek zonder de uitkomst te veranderen: de qkv-projectie
en de fusielaag rekenen per stukje van de batch, en het resultaat wordt weer
aaneengezet. Aandacht en fusie zijn per batch-element onafhankelijk, dus dit is
wiskundig hetzelfde -- alleen met kleinere tussenstappen.

Gebruik:

    import zuinig
    zuinig.activeer(batch=4)

...voor je het model aanroept. Zonder aanroep verandert er niets.
"""
from __future__ import annotations

import typing as tp

import torch

BATCH = 4
_geactiveerd = False


def _chunk_forward(orig: tp.Callable, batch: int) -> tp.Callable:
    def nieuw(self, x: torch.Tensor, ids: torch.Tensor) -> torch.Tensor:
        b = x.shape[0]
        if b <= batch:
            return orig(self, x, ids)
        delen = [orig(self, x[i:i + batch], ids) for i in range(0, b, batch)]
        return torch.cat(delen, 0)
    return nieuw


def _chunk_fuse(orig: tp.Callable, batch: int) -> tp.Callable:
    def nieuw(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        b = x.shape[0]
        if b <= batch:
            return orig(self, x, skip)
        delen = [orig(self, x[i:i + batch], skip[i:i + batch]) for i in range(0, b, batch)]
        return torch.cat(delen, 0)
    return nieuw


def activeer(batch: int = BATCH) -> None:
    """Zet de stukgewijze berekening aan (idempotent)."""
    global _geactiveerd
    if _geactiveerd:
        return
    from deformer.model import blocks, layers

    layers.JointAttention.forward = _chunk_forward(layers.JointAttention.forward, batch)
    blocks.JointFusionLayer._fuse = _chunk_fuse(blocks.JointFusionLayer._fuse, batch)
    _geactiveerd = True
