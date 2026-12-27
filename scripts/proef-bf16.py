#!/usr/bin/env python3
"""Proef: een venster met bf16-autocast plus stukgewijze aandacht."""
import os, resource, sys, time

os.environ["OMP_NUM_THREADS"] = "2"
os.environ["MALLOC_ARENA_MAX"] = "2"
import torch

torch.set_num_threads(2)


def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def log(t):
    print(f"[{time.strftime('%H:%M:%S')}] {t} (maxRSS {rss():.0f} MB)", flush=True)


sys.path.insert(0, "worker")
import zuinig

zuinig.activeer(batch=2)
log("start bf16 + chunk")
from deformer import load_model

model = load_model(sys.argv[1], device="cpu")
log("model geladen")
x = torch.zeros(1, 2, model.cfg.segment_samples)
t0 = time.time()
with torch.no_grad(), torch.autocast("cpu", dtype=torch.bfloat16):
    uit = model(x)
log(f"1 venster klaar in {time.time()-t0:.1f}s uit {tuple(uit.shape)}")
