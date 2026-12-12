"""Enquadramento do Short (Victor 12/12: "focado na pessoa que está falando e mostrar todo o cenário").

O antigo pegava o MAIOR rosto (Haar) e recortava 9:16 nele. Isso errava em três casos vistos nos cortes de 11/12:
  - react/tela dividida e podcast a dois: mostrava a outra pessoa (às vezes nunca quem falava);
  - tomada sem rosto (B-roll, tela, gráfico, texto do vídeo): recortava o meio e cortava o texto e o cenário;
  - rosto de perfil não detectado: herdava a posição da tomada anterior.

Agora, por tomada (troca só quando a câmera corta):
  - detector de rosto YuNet (pega perfil e rosto pequeno) com pontos da boca;
  - acompanha cada rosto e mede o movimento da BOCA (descontado o balanço da cabeça) para saber QUEM FALA;
  - 1 pessoa, ou todas cabem no 9:16 -> recorte em tela cheia nela(s);
  - várias pessoas que não cabem -> recorte em quem fala, trocando quando outra pessoa passa a falar (mín. 1,5 s);
  - texto do próprio vídeo (tarjas, listas) que o recorte fatiaria -> quadro inteiro;
  - sem rosto, rosto minúsculo (plano aberto) ou sem saber quem fala -> quadro INTEIRO (16:9 inteiro na largura, fundo
    com o próprio quadro desfocado), para não cortar cenário nem texto.
"""
from __future__ import annotations
import subprocess
from pathlib import Path
import numpy as np, cv2

MODELO = Path(__file__).resolve().parent / "modelos" / "face_detection_yunet_2023mar.onnx"
AW = 640                 # largura da análise
PASSO = 3                # analisa 1 de cada 3 quadros (10 por segundo a 30 fps)


def _det(w: int, h: int):
    try:
        return cv2.FaceDetectorYN.create(str(MODELO), "", (w, h), 0.75, 0.3, 5000)
    except Exception:
        return None


def _haar():
    return cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")


def _patch(g: np.ndarray, x0, y0, x1, y1, sz=(32, 16)):
    H, W = g.shape
    x0, y0 = max(0, int(x0)), max(0, int(y0)); x1, y1 = min(W, int(x1)), min(H, int(y1))
    if x1 - x0 < 4 or y1 - y0 < 3:
        return None
    p = cv2.resize(g[y0:y1, x0:x1], sz, interpolation=cv2.INTER_AREA).astype(np.float32)
    return (p - p.mean()) / (p.std() + 8.0)


def _textos(bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Caixas de texto queimado no vídeo (títulos, tarjas, legendas do original): linhas largas de alto contraste."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY); H, W = g.shape
    grad = cv2.morphologyEx(g, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (int(W * 0.02), 2)))
    _, _, st, _ = cv2.connectedComponentsWithStats(bw)
    return [(int(x), int(y), int(w), int(h)) for x, y, w, h, a in st[1:]
            if H * 0.025 < h < H * 0.12 and w > h * 2.5 and w > W * 0.06 and a / (w * h) > 0.45]


def analisar(src, a: float, dur: float, fps: int) -> dict:
    """Lê o trecho uma vez (10 qps, 640 px) e devolve cortes de câmera e rostos por amostra."""
    SWh = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(src)],
                         capture_output=True, text=True, check=True).stdout.strip().split(",")
    SW, SH = int(SWh[0]), int(SWh[1])
    ah = int(round(AW * SH / SW / 2) * 2)
    rate = fps / PASSO
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-i", str(src), "-t", f"{dur:.3f}", "-r", f"{rate}",
                           "-vf", f"scale={AW}:{ah}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    det = _det(AW, ah); haar = None if det is not None else _haar()
    amostras, smalls, textos = [], [], []
    tam = AW * ah * 3
    while True:
        buf = rd.stdout.read(tam)
        if len(buf) < tam:
            break
        f = np.frombuffer(buf, np.uint8).reshape(ah, AW, 3)
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        textos.append(_textos(f) if len(amostras) % 3 == 0 else None)
        smalls.append(cv2.resize(g, (96, int(96 * ah / AW))).astype(np.int16))
        faces = []
        if det is not None:
            _, r = det.detect(f)
            for d in (r if r is not None else []):
                x, y, w, h = d[:4]; s = float(d[14])
                if h < ah * 0.05:
                    continue
                mlx, mly, mrx, mry = d[10:14]
                mw = max(mrx - mlx, w * 0.3); my = (mly + mry) / 2
                boca = _patch(g, mlx - mw * 0.25, my - h * 0.12, mrx + mw * 0.25, my + h * 0.16)
                olhos = _patch(g, d[4] - w * 0.15, min(d[5], d[7]) - h * 0.12, d[6] + w * 0.15, max(d[5], d[7]) + h * 0.08)
                faces.append({"c": (x + w / 2, y + h / 2), "w": w, "h": h, "s": s, "boca": boca, "olhos": olhos})
        else:
            for (x, y, w, h) in haar.detectMultiScale(g, 1.1, 6, minSize=(24, 24)):
                faces.append({"c": (x + w / 2, y + h / 2), "w": w, "h": h, "s": 0.7,
                              "boca": _patch(g, x + w * 0.25, y + h * 0.62, x + w * 0.75, y + h * 0.95),
                              "olhos": _patch(g, x + w * 0.15, y + h * 0.25, x + w * 0.85, y + h * 0.5)})
        amostras.append(faces)
    rd.stdout.close(); rd.wait()
    N = len(amostras)
    cortes = [0] + [i for i in range(1, N) if np.mean(np.abs(smalls[i] - smalls[i - 1])) > 22] + [N]
    limpos = [0]
    for c in cortes[1:]:
        if c - limpos[-1] >= 5 or c == N:          # tomada de pelo menos 0,5 s
            limpos.append(c)
    if limpos[-1] != N:
        limpos.append(N)
    return {"SW": SW, "SH": SH, "k": SW / AW, "ah": ah, "N": N, "cortes": sorted(set(limpos)), "amostras": amostras,
            "textos": textos}


def _trilhas(amostras: list[list[dict]], s: int, e: int) -> list[dict]:
    """Junta os rostos de amostras seguidas da mesma tomada em trilhas (mesma pessoa)."""
    tr: list[dict] = []
    for i in range(s, e):
        livres = list(range(len(tr)))
        for f in sorted(amostras[i], key=lambda f: -f["h"]):
            best, bd = None, 1e9
            for j in livres:
                t = tr[j]; d = np.hypot(f["c"][0] - t["c"][0], f["c"][1] - t["c"][1])
                if d < max(f["w"], t["w"]) * 0.8 and d < bd:
                    best, bd = j, d
            if best is None:
                tr.append({"c": f["c"], "w": f["w"], "obs": []}); best = len(tr) - 1
            else:
                livres.remove(best)
            t = tr[best]
            if t["obs"] and t["obs"][-1]["i"] == i - 1:
                p = t["obs"][-1]
                mov = 0.0
                if f["boca"] is not None and p["boca"] is not None:
                    mov = float(np.mean(np.abs(f["boca"] - p["boca"])))
                    if f["olhos"] is not None and p["olhos"] is not None:
                        mov = max(0.0, mov - 0.8 * float(np.mean(np.abs(f["olhos"] - p["olhos"]))))
                f = {**f, "mov": mov}
            t["obs"].append({**f, "i": i}); t["c"] = f["c"]; t["w"] = f["w"]
    n = e - s
    return [t for t in tr if len(t["obs"]) >= max(3, 0.3 * n) and float(np.median([o["s"] for o in t["obs"]])) >= 0.8]


def _corta_texto(an: dict, s: int, e: int, cx: float, cw: float) -> bool:
    """O recorte centrado em cx (px da fonte) fatiaria texto do vídeo nesta tomada? (2+ linhas cortadas pela borda)"""
    k = an["k"]; a0, a1 = (cx - cw / 2) / k, (cx + cw / 2) / k
    a0, a1 = max(0, a0), max(0, a0) + cw / k
    if a1 > AW:
        a0, a1 = AW - cw / k, AW
    vistos = cortados = 0
    for i in range(s, e):
        tb = an["textos"][i]
        if tb is None:
            continue
        vistos += 1
        n = sum(1 for x, y, w, h in tb if (x < a0 < x + w - 4) or (x + 4 < a1 < x + w))
        cortados += n >= 2
    return vistos > 0 and cortados >= max(1, 0.3 * vistos)


def plano(src, a: float, dur: float, fps: int, W: int, H: int) -> list[dict]:
    """Um item por quadro de saída: {"modo": "recorte", "cx", "cy"} ou {"modo": "inteiro"}."""
    an = analisar(src, a, dur, fps)
    SW, SH, k = an["SW"], an["SH"], an["k"]
    cw = min(SW, SH * W / H)                      # largura do recorte 9:16 na fonte
    if SW / SH < 1.0:                             # fonte já vertical: só preenche a tela
        return [{"modo": "recorte", "cx": SW / 2, "cy": SH / 2}] * int(dur * fps + 2)
    por_amostra: list[dict] = [{"modo": "inteiro"}] * an["N"]
    cortes = an["cortes"]
    for j in range(len(cortes) - 1):
        s, e = cortes[j], cortes[j + 1]
        tr = _trilhas(an["amostras"], s, e)
        if not tr:
            continue                                                  # sem rosto: cenário inteiro
        for t in tr:
            t["cx"] = float(np.median([o["c"][0] for o in t["obs"]])) * k
            t["cy"] = float(np.median([o["c"][1] for o in t["obs"]])) * k
            t["hh"] = float(np.median([o["h"] for o in t["obs"]])) * k
            t["ww"] = float(np.median([o["w"] for o in t["obs"]])) * k
        grandes = [t for t in tr if t["hh"] >= SH * 0.09]
        if not grandes:
            continue                                                  # plano aberto, gente pequena: cenário inteiro
        mx = max(t["hh"] for t in grandes)
        tr = [t for t in grandes if t["hh"] >= mx * 0.45]             # ignora rostos de fundo (plateia, TV ao fundo)
        x0 = min(t["cx"] - t["ww"] * 0.8 for t in tr); x1 = max(t["cx"] + t["ww"] * 0.8 for t in tr)
        if len(tr) == 1 or x1 - x0 <= cw:
            cx = (x0 + x1) / 2 if len(tr) > 1 else tr[0]["cx"]
            cy = float(np.mean([t["cy"] for t in tr]))
            if _corta_texto(an, s, e, cx, cw):
                continue                                              # texto do vídeo seria fatiado: cenário inteiro
            por_amostra[s:e] = [{"modo": "recorte", "cx": cx, "cy": cy}] * (e - s)
            continue
        # várias pessoas que não cabem juntas: quem fala, janela de ~1 s
        jan = 10
        falante = []
        for w0 in range(s, e, jan):
            notas = []
            for t in tr:
                ms = [o.get("mov", 0.0) for o in t["obs"] if w0 <= o["i"] < w0 + jan and "mov" in o]
                notas.append(float(np.mean(ms)) if len(ms) >= 2 else -1.0)
            ordem = np.argsort(notas)[::-1]
            top = notas[ordem[0]]; seg = notas[ordem[1]] if len(ordem) > 1 else 0.0
            falante.append(int(ordem[0]) if top > 0.12 and top > seg * 1.25 else None)
        # preenche janelas indecisas com o vizinho e tira trocas curtas (< 1,5 s)
        ult = next((f for f in falante if f is not None), None)
        if ult is None:
            continue                                                  # não deu para saber quem fala: cenário inteiro
        for i in range(len(falante)):
            if falante[i] is None:
                falante[i] = ult
            ult = falante[i]
        mudou = True
        while mudou:
            mudou = False
            runs = []
            for i, f in enumerate(falante):
                if runs and runs[-1][0] == f:
                    runs[-1][2] = i + 1
                else:
                    runs.append([f, i, i + 1])
            for r_i, (f, i0, i1) in enumerate(runs):
                if len(runs) > 1 and i1 - i0 < 2:
                    viz = runs[r_i - 1][0] if r_i > 0 else runs[r_i + 1][0]
                    falante[i0:i1] = [viz] * (i1 - i0); mudou = True
                    break
        if any(_corta_texto(an, s, e, tr[f]["cx"], cw) for f in set(falante)):
            continue
        for wi, f in enumerate(falante):
            t = tr[f]
            i0 = s + wi * jan; i1 = min(e, i0 + jan)
            por_amostra[i0:i1] = [{"modo": "recorte", "cx": t["cx"], "cy": t["cy"]}] * (i1 - i0)
    n_out = int(dur * fps + 2)
    return [por_amostra[min(an["N"] - 1, i // PASSO)] if an["N"] else {"modo": "inteiro"} for i in range(n_out)]


def recorte(f: np.ndarray, p: dict, W: int, H: int) -> np.ndarray:
    SH, SW = f.shape[:2]
    ch = SH; cw = ch * W / H
    if cw > SW:
        cw = SW; ch = cw * H / W
    x0 = int(np.clip(p["cx"] - cw / 2, 0, SW - cw)); y0 = int(np.clip(p["cy"] - ch * 0.42, 0, SH - ch))
    return cv2.resize(f[y0:y0 + int(ch), x0:x0 + int(cw)], (W, H), interpolation=cv2.INTER_LANCZOS4)


def inteiro(f: np.ndarray, W: int, H: int, y_centro: float | None = None) -> np.ndarray:
    """Quadro inteiro no meio, sem cortar nada; o resto da tela é o próprio quadro ampliado, desfocado e escurecido."""
    SH, SW = f.shape[:2]
    esc = min(W / SW, H / SH)
    fw, fh = int(round(SW * esc / 2) * 2), int(round(SH * esc / 2) * 2)
    cob = max(W / SW, H / SH)
    bw, bh = int(SW * cob), int(SH * cob)
    peq = cv2.resize(f, (max(2, bw // 24), max(2, bh // 24)), interpolation=cv2.INTER_AREA)
    peq = cv2.GaussianBlur(peq, (0, 0), 1.6)
    fundo = cv2.resize(peq, (bw, bh), interpolation=cv2.INTER_LINEAR)
    bx, by = (bw - W) // 2, (bh - H) // 2
    out = (fundo[by:by + H, bx:bx + W].astype(np.float32) * 0.45).astype(np.uint8)
    y = int((H - fh) / 2 if y_centro is None else np.clip(y_centro - fh / 2, 0, H - fh)); x = (W - fw) // 2
    out[y:y + fh, x:x + fw] = cv2.resize(f, (fw, fh), interpolation=cv2.INTER_LANCZOS4 if esc > 1 else cv2.INTER_AREA)
    return out
