#!/usr/bin/env python3
"""Meet geheugen en tijd van een venster, met de zuinige modus aan."""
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
zuinig.activeer(batch=int(sys.argv[2]) if len(sys.argv) > 2 else 4)
log("start (zuinige modus aan)")
from deformer import load_model
model = load_model(sys.argv[1], device="cpu")
log("model geladen")
seg = model.cfg.segment_samples
x = torch.zeros(1, 2, seg)
t0 = time.time()
with torch.no_grad():
    uit = model(x)
log(f"1 venster klaar in {time.time()-t0:.1f}s, uit {tuple(uit.shape)}")
