"""Narração grátis em português do Brasil com Kokoro-82M (roda no venv /opt/kokoro). argv: texto, voz, saída.wav"""
import os, sys
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
import numpy as np, soundfile as sf
from kokoro import KPipeline

texto, voz, out = sys.argv[1], sys.argv[2], sys.argv[3]
pipe = KPipeline(lang_code="p", repo_id="hexgrad/Kokoro-82M")
partes = [r.audio.numpy().astype(np.float32) for r in pipe(texto, voice=voz, speed=1.08)]
sf.write(out, np.concatenate(partes), 24000)
