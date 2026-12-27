#!/usr/bin/env python3
"""Meet het geheugen van exact een venster, met zuinige instellingen."""
import os, resource, sys, time
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["MALLOC_ARENA_MAX"] = "1"
import torch
torch.set_num_threads(1)

def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

def log(t):
    print(f"[{time.strftime('%H:%M:%S')}] {t} (maxRSS {rss():.0f} MB)", flush=True)

log("start")
from deformer import load_model
model = load_model(sys.argv[1], device="cpu")
log("model geladen")
seg = model.cfg.segment_samples
log(f"latent_shape={model.cfg.latent_shape()} seg={seg}")
x = torch.zeros(1, 2, seg)
t0 = time.time()
with torch.no_grad():
    uit = model(x)
log(f"1 venster klaar in {time.time()-t0:.1f}s, uit {tuple(uit.shape)}")
uit2 = uit.float().clone()
log("klaar")
