#!/usr/bin/env python3
"""Kleine proef: laad model, scheid 1 venster, print geheugen per stap."""
import os, sys, time, resource
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

def log(tekst):
    print(f"[{time.strftime('%H:%M:%S')}] {tekst} (maxRSS {rss():.0f} MB)", flush=True)

log("start")
import torch
log(f"torch {torch.__version__}")
from deformer import Separator, load_model, read_audio, write_audio
log("deformer import ok")
model = load_model(sys.argv[1], device="cpu")
log("model geladen")
sep = Separator(model, overlap=0.5, batch_size=1)
log(f"separator, segment_samples={sep.cfg.segment_samples}, sources={len(sep.cfg.sources)}")
wav, sr = read_audio(sys.argv[2])
log(f"audio gelezen {tuple(wav.shape)} sr={sr}")
t0 = time.time()
uit = sep.separate(wav, sr)
log(f"gescheiden in {time.time()-t0:.1f}s, {len(uit)} stembanden")
for naam, sig in list(uit.items())[:3]:
    log(f"  {naam}: {tuple(sig.shape)}")
log("klaar")
