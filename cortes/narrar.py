"""Narração curta de abertura (voz nossa): Kokoro pt-BR; reserva edge-tts; sem voz = cartão mudo."""
from __future__ import annotations
import os, shutil, sys
from pathlib import Path
from comum import CFG, HERE, log, sh


def narrar(texto: str, out: Path) -> Path | None:
    py = os.environ.get("KOKORO_PYTHON", "/opt/kokoro/bin/python")
    if Path(py).exists():
        try:
            sh([py, HERE / "kokoro_pt.py", texto, CFG["voz"], out], timeout=600)
            if out.exists() and out.stat().st_size > 20_000:
                return out
        except Exception as e:
            log(f"[narrar] Kokoro falhou: {str(e)[-200:]}")
    try:
        mp3 = out.with_suffix(".mp3")
        sh([sys.executable, "-m", "edge_tts", "--voice", CFG["voz_reserva"], "--rate=+8%", "--text", texto, "--write-media", mp3], timeout=120)
        sh(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ar", "24000", "-ac", "1", out])
        return out
    except Exception as e:
        log(f"[narrar] edge-tts falhou: {str(e)[-200:]}")
    return None
