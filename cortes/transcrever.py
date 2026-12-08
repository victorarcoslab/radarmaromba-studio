"""Transcrição própria com tempo por palavra (faster-whisper, CPU, grátis). Roda na nuvem.
Devolve [{"t": início da palavra em s, "w": palavra com pontuação}]: a pontuação é o que permite cortar em fim de frase."""
from __future__ import annotations
import os
from pathlib import Path
from comum import log

_modelo = None


def transcrever(audio: Path) -> list[dict]:
    global _modelo
    from faster_whisper import WhisperModel
    if _modelo is None:
        _modelo = WhisperModel(os.environ.get("WHISPER_MODELO", "small"), device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    # decodifica com o ffmpeg (o leitor embutido do faster-whisper quebra com PyAV novo)
    import subprocess, numpy as np
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
    onda = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    # trava de idioma: se a faixa baixada não for a fala original em português (ex.: dublagem automática), não transcreve
    try:
        meio = len(onda) // 2
        idioma, prob, _ = _modelo.detect_language(onda[max(0, meio - 16000 * 15): meio + 16000 * 15])
        if idioma != "pt" and prob >= 0.6:
            log(f"[transcrever] {audio.name}: áudio em '{idioma}' ({prob:.2f}), não é a faixa original em português; vídeo pulado")
            return []
    except Exception as e:
        log(f"[transcrever] conferência de idioma indisponível ({str(e)[:80]})")
    segs, info = _modelo.transcribe(onda, language="pt", beam_size=1, word_timestamps=True, vad_filter=True,
                                    condition_on_previous_text=False)
    out = []
    for s in segs:
        for w in s.words or []:
            t = w.word.strip()
            if t:
                out.append({"t": round(w.start, 2), "f": round(w.end, 2), "w": t})
    log(f"[transcrever] {audio.name}: {len(out)} palavras em {info.duration:.0f} s de áudio")
    return out
