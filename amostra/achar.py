"""Amostra única (thread 'Fazer amostra motion graphics da Missão'): acha UM corte do MBL com chance de bombar.
Não grava o estado do canal (só lê). Etapas: refs (nuvem) -> audio (PC) -> local (nuvem) -> video (PC) -> palavras (nuvem)."""
from __future__ import annotations
import json, re, sys, os, unicodedata, difflib, subprocess, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cortes"))
OUT = Path(__file__).resolve().parent / "out"; OUT.mkdir(exist_ok=True)
PICK = OUT / "pick.json"
if not PICK.exists():
    PICK.write_text((OUT.parent / "pick.json").read_text(encoding="utf-8"), encoding="utf-8")


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return [w for w in re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).split() if w]


def refs():
    import comum
    comum.CFG["ref_por_rodada"] = 6
    import referencias
    try:
        referencias.atualizar()
    except Exception as e:
        print("referencias falhou:", e)
    db = comum.ler("referencias.json", {})
    cand = [dict(v, ref=k) for k, v in db.items() if v.get("original") and v.get("fala_inicio") and v.get("fala_fim")]
    print(json.dumps(cand, ensure_ascii=False, indent=1))
    cand.sort(key=lambda v: (v["tipo"] != "short", -(v["sucesso"] * v["views"] ** 0.5)))
    if cand:
        p = cand[0]; pick = {"video": p["original"], "fala_inicio": p["fala_inicio"], "fala_fim": p["fala_fim"], "ref": p}
    else:  # reserva: melhor momento já escolhido pelo pipeline
        fila = comum.ler("fila.json", [])
        c = sorted([c for c in fila if c["tipo"] == "short"], key=lambda c: -c["nota"])[0]
        pick = {"video": c["video"], "inicio": c["inicio"], "fim": c["fim"], "ref": c}
    PICK.write_text(json.dumps(pick, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ESCOLHIDO:", json.dumps(pick, ensure_ascii=False)[:600])


def ytdlp(args):
    js = ["--js-runtimes", "node"] if shutil.which("node") else []
    import imageio_ffmpeg
    r = subprocess.run([sys.executable, "-m", "yt_dlp", *js, "--ffmpeg-location", imageio_ffmpeg.get_ffmpeg_exe(), "--no-warnings", "--no-part", *args],
                       capture_output=True, text=True, timeout=3000)
    print(r.stdout[-1500:], r.stderr[-1500:])
    return r.returncode


def audio():
    p = json.loads(PICK.read_text(encoding="utf-8"))
    if "inicio" in p:
        print("tempos já conhecidos"); return
    ytdlp(["-f", "ba[ext=m4a]/ba", "-o", str(OUT / "orig_audio.%(ext)s"), f"https://www.youtube.com/watch?v={p['video']}"])


def achar(words, frase, depois=0.0):
    alvo = norm(frase); toks = [(norm(w["w"]) or [""])[0] for w in words]
    n = len(alvo); best = (0, None)
    for i in range(len(words) - n):
        if words[i]["t"] < depois: continue
        r = difflib.SequenceMatcher(None, toks[i:i + n], alvo).ratio()
        if r > best[0]: best = (r, i)
    return best


def local():
    p = json.loads(PICK.read_text(encoding="utf-8"))
    if "inicio" not in p:
        import transcrever
        a = next(OUT.glob("orig_audio.*"))
        os.environ["WHISPER_MODELO"] = "small"
        ws = transcrever.transcrever(a)
        r1, i = achar(ws, p["fala_inicio"])
        r2, j = achar(ws, p["fala_fim"], ws[i]["t"] if i is not None else 0)
        print("match", r1, r2)
        (OUT / "transcricao.json").write_text(json.dumps(ws, ensure_ascii=False), encoding="utf-8")
        j_end = min(len(ws) - 1, j + len(norm(p["fala_fim"])) - 1)
        k = j_end
        while k < len(ws) - 1 and ws[k]["w"][-1] not in ".!?" and ws[k + 1]["t"] - ws[j_end]["f"] < 5:
            k += 1
        j_end = k
        p.update(inicio=ws[i]["t"], fim=ws[j_end]["f"], match=[r1, r2])
        PICK.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    print("TRECHO", p["inicio"], p["fim"])


def video():
    p = json.loads(PICK.read_text(encoding="utf-8"))
    a, b = max(0, float(p["inicio"]) - 3), float(p["fim"]) + 3
    p["folga"] = float(p["inicio"]) - a
    PICK.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    ytdlp(["-f", "bv*[height<=1080][vcodec^=avc]+ba[ext=m4a]/bv*[height<=1080]+ba/b", "--download-sections", f"*{a:.2f}-{b:.2f}",
           "--force-keyframes-at-cuts", "--merge-output-format", "mp4", "-o", str(OUT / "trecho.mp4"), f"https://www.youtube.com/watch?v={p['video']}"])
    for f in OUT.glob("orig_audio.*"): f.unlink()


def palavras():
    from faster_whisper import WhisperModel
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(OUT / "trecho.mp4"), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
    onda = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    m = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
    segs, _ = m.transcribe(onda, language="pt", beam_size=5, word_timestamps=True, vad_filter=False,
                           initial_prompt="Renan Santos, Arthur do Val, Kim Kataguiri, Ana Hering, MBL, Partido Missão, Lula, Bolsonaro, STF.")
    out = [{"t": round(w.start, 2), "f": round(w.end, 2), "w": w.word.strip()} for s in segs for w in (s.words or []) if w.word.strip()]
    (OUT / "palavras.json").write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
    print(" ".join(w["w"] for w in out))



def conferir():
    """O Gemini ouve o trecho e corrige a legenda (mesmo método dos cortes do canal)."""
    import legendas
    ws = json.loads((OUT / "palavras.json").read_text(encoding="utf-8"))
    novas = legendas.conferir_com_audio(ws, OUT / "trecho.mp4")
    (OUT / "palavras_conferidas.json").write_text(json.dumps(novas, ensure_ascii=False, indent=0), encoding="utf-8")
    for a, b in zip(ws, novas):
        if a["w"] != b["w"]: print("TROCA", a["t"], a["w"], "->", b["w"])
    print(" ".join(w["w"] for w in novas))


if __name__ == "__main__":
    globals()[sys.argv[1]]()
