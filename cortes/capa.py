"""Capa (thumbnail) no estilo pedido pelo Victor: print do próprio vídeo, rosto em destaque, quadro menor com seta
vermelha, legenda curta no topo e texto ENORME embaixo em branco/amarelo/vermelho com contorno preto.
Também gera o cartão de abertura dos Shorts (mesma linguagem, em pé). Só PIL + OpenCV; nenhuma marca de terceiros."""
from __future__ import annotations
import math
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from comum import FONTES_DIR

CORES = {"branco": (255, 255, 255), "amarelo": (255, 230, 0), "vermelho": (255, 40, 40)}
BLACK = str(FONTES_DIR / "Montserrat-Black.ttf")
EXTRA = str(FONTES_DIR / "Montserrat-ExtraBold.ttf")
_cascata = None


def rostos(bgr) -> list[tuple[int, int, int, int]]:
    global _cascata
    if _cascata is None:
        _cascata = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    s = 640 / max(g.shape[1], 1)
    p = cv2.resize(g, None, fx=s, fy=s) if s < 1 else g
    s = s if s < 1 else 1.0
    fs = _cascata.detectMultiScale(p, 1.12, 6, minSize=(int(p.shape[0] * 0.09),) * 2)
    return sorted([tuple(int(v / s) for v in f) for f in fs], key=lambda f: -f[2] * f[3])


def quadro(video: str, t: float):
    cap = cv2.VideoCapture(video)
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, fr = cap.read()
    cap.release()
    return fr if ok else None


def _amostras(video: str, ini: float, fim: float, alvo: float) -> list[dict]:
    """Quadros candidatos do trecho com rosto medido: 1 a cada ~1,2 s (no máximo 45) + vizinhos do tempo sugerido."""
    n = int(min(45, max(14, (fim - ini) / 1.2)))
    ts = sorted({round(ini + (fim - ini) * (i + 0.5) / n, 2) for i in range(n)} | {round(alvo + d, 2) for d in (-1.0, -0.4, 0, 0.4, 1.0) if ini <= alvo + d <= fim})
    cands = []
    for t in ts:
        fr = quadro(video, t)
        if fr is None:
            continue
        fs = rostos(fr)
        nit = cv2.Laplacian(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
        area = (fs[0][2] * fs[0][3]) / (fr.shape[0] * fr.shape[1]) if fs else 0
        perto = 1.25 if abs(t - alvo) <= 1.5 else 1.0
        hist = cv2.normalize(cv2.calcHist([cv2.resize(fr, (160, 90))], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3), None).flatten()
        cands.append({"t": t, "fr": fr, "rosto": fs[0] if fs else None, "nota": (area * 40 + 0.2) * min(nit, 400) * perto, "hist": hist})
    return cands


def _folha(cands: list[dict], out: str) -> None:
    """Folha numerada dos candidatos (4 colunas) para o Gemini escolher."""
    w, h, cols = 480, 270, 4
    lin = (len(cands) + cols - 1) // cols
    folha = Image.new("RGB", (cols * w, lin * h), (0, 0, 0)); d = ImageDraw.Draw(folha)
    f = _fonte(BLACK, 54)
    for i, c in enumerate(cands):
        x, y = (i % cols) * w, (i // cols) * h
        folha.paste(_pil(c["fr"]).resize((w, h)), (x, y))
        d.text((x + 12, y + 4), str(i + 1), font=f, fill=(255, 230, 0), stroke_width=6, stroke_fill=(0, 0, 0))
    folha.save(out, quality=85)


def escolher_quadros(video: str, ini: float, fim: float, alvo: float, m: dict | None = None):
    """(principal, secundário). O principal é o rosto de quem fala num momento expressivo e ligado ao assunto:
    os 12 melhores quadros com rosto vão numa folha numerada e o Gemini escolhe; sem Gemini vale a medida (rosto
    grande + nitidez). O secundário só existe se houver outro rosto/imagem do assunto no próprio vídeo."""
    cands = _amostras(video, ini, fim, alvo)
    if not cands:
        raise RuntimeError("não consegui ler quadros do vídeo")
    com_rosto = sorted([c for c in cands if c["rosto"]], key=lambda c: -c["nota"])
    finalistas = []
    for c in com_rosto:                                   # espalhados no tempo, sem quadros quase iguais
        if all(abs(c["t"] - o["t"]) > 0.8 for o in finalistas):
            finalistas.append(c)
        if len(finalistas) >= 12:
            break
    extras = [c for c in cands if not c["rosto"]]
    if extras and finalistas:                              # até 4 quadros sem rosto (tela, notícia, outra cena) para o quadro menor
        extras = sorted(extras, key=lambda c: cv2.compareHist(finalistas[0]["hist"], c["hist"], cv2.HISTCMP_CORREL))[:4]
    else:
        extras = []
    if not finalistas:
        return max(cands, key=lambda c: c["nota"]), None
    main, sec = finalistas[0], None
    if m is not None and len(finalistas) > 1:
        try:
            from llm import ask_json
            todos = finalistas + extras
            folha = str(Path(video).with_suffix(".folha.jpg"))
            _folha(todos, folha)
            texto = " ".join(s["t"] for l in m.get("capa_linhas", []) for s in l)
            r = ask_json("Você escolhe a foto da capa (thumbnail) de um vídeo de musculação e fitness no YouTube. Responda só JSON.",
                         f"A imagem é uma folha com quadros numerados do próprio vídeo. Título: {m.get('titulo', '')}. Texto grande da capa: {texto}. "
                         f"Quem fala: {m.get('fonte', '')}. Assunto: {m.get('assunto', '')}.\n"
                         "1) principal: o número do quadro em que QUEM FALA aparece de frente, com o rosto nítido, olhos abertos e a expressão mais forte "
                         "e que combina com o título (indignado, irônico, sério, rindo...). Nunca escolha boca torta no meio de uma sílaba, olho fechado, "
                         "rosto cortado, borrado ou coberto por texto.\n"
                         "2) secundario: o número de um quadro que mostra OUTRA pessoa ou a imagem do assunto de que se fala (vídeo exibido, notícia, foto), "
                         "se existir; se todos mostram a mesma pessoa no mesmo cenário, responda 0.\n"
                         'JSON: {"principal": n, "secundario": n, "motivo": "curto"}', images=[folha], temperature=0.2)
            i, j = int(r.get("principal", 0)), int(r.get("secundario", 0) or 0)
            if 1 <= i <= len(todos) and todos[i - 1]["rosto"]:
                main = todos[i - 1]
            if 1 <= j <= len(todos) and j != i:
                sec = todos[j - 1]
        except Exception as e:
            print(f"[capa] Gemini não escolheu o quadro ({str(e)[:120]}); vale a medida", flush=True)
    return main, sec


def _pil(bgr) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def recorte(c: dict, W: int, H: int, fx: float, fy: float, frac_rosto: float) -> Image.Image:
    """Recorta o quadro em WxH pondo o centro do rosto em (fx, fy) e o rosto com ~frac_rosto da altura."""
    im = _pil(c["fr"]); iw, ih = im.size
    ar = W / H
    ch = ih; cw = ch * ar
    if cw > iw:
        cw = iw; ch = cw / ar
    cx, cy = iw / 2, ih / 2
    if c["rosto"]:
        x, y, w, h = c["rosto"]
        z = min(2.6, max(1.0, (h / frac_rosto) and (ch / (h / frac_rosto))))
        ch, cw = ch / z, cw / z
        cx, cy = x + w / 2 - (fx - 0.5) * cw, y + h / 2 - (fy - 0.5) * ch
    x0 = min(max(0, cx - cw / 2), iw - cw); y0 = min(max(0, cy - ch / 2), ih - ch)
    im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((W, H), Image.LANCZOS)
    im = ImageEnhance.Color(im).enhance(1.22); im = ImageEnhance.Contrast(im).enhance(1.1)
    return ImageEnhance.Sharpness(im).enhance(1.4)


def _fonte(path: str, size: int):
    return ImageFont.truetype(path, size)


def linhas_texto(img: Image.Image, linhas: list[list[dict]], larg_max: int, y_base: int, tam_max: int, entre: float = 1.02) -> int:
    """Desenha as linhas enormes (de baixo para cima a partir de y_base). Devolve o y do topo do bloco."""
    d = ImageDraw.Draw(img)
    y = y_base
    for segs in reversed(linhas):
        texto = " ".join(s["t"] for s in segs)
        tam = tam_max
        while tam > 40 and _fonte(BLACK, tam).getlength(texto) > larg_max:
            tam -= 4
        f = _fonte(BLACK, tam)
        asc = f.getbbox("ÁGM")
        alt = asc[3] - asc[1]
        y -= int(alt * entre) + int(tam * 0.12)
        x = (img.width - f.getlength(texto)) / 2
        borda = max(6, int(tam * 0.085))
        for i, s in enumerate(segs):
            t = s["t"] + (" " if i < len(segs) - 1 else "")
            d.text((x + borda * 0.5, y - asc[1] + borda * 0.6), t, font=f, fill=(0, 0, 0), stroke_width=borda, stroke_fill=(0, 0, 0))
            x += f.getlength(t)
        x = (img.width - f.getlength(texto)) / 2
        for i, s in enumerate(segs):
            t = s["t"] + (" " if i < len(segs) - 1 else "")
            d.text((x, y - asc[1]), t, font=f, fill=CORES.get(s.get("cor"), CORES["branco"]), stroke_width=borda, stroke_fill=(0, 0, 0))
            x += f.getlength(t)
    return y


def _degrade(img: Image.Image, y0: int, forca: int = 235) -> None:
    W, H = img.size
    g = Image.new("L", (1, H), 0)
    for y in range(y0, H):
        g.putpixel((0, y), int(forca * min(1.0, ((y - y0) / max(1, (H - y0) * 0.55))) ** 1.3))
    img.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), g.resize((W, H)))


def seta(img: Image.Image, p0, p1, curva: float = 0.35, esp: int = 20) -> None:
    """Seta vermelha curva de p0 até p1, com contorno branco."""
    d = ImageDraw.Draw(img)
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    c = (mx + dy * curva, my - dx * curva)
    pts = [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0], (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1])
           for t in [i / 30 for i in range(0, 27)]]
    ang = math.atan2(p1[1] - pts[-1][1], p1[0] - pts[-1][0])
    L = esp * 2.6

    def ponta(e):
        tip = (p1[0] + math.cos(ang) * e, p1[1] + math.sin(ang) * e)
        b = (p1[0] - math.cos(ang) * L, p1[1] - math.sin(ang) * L)
        l = (b[0] + math.cos(ang + math.pi / 2) * (L * 0.75 + e), b[1] + math.sin(ang + math.pi / 2) * (L * 0.75 + e))
        r = (b[0] + math.cos(ang - math.pi / 2) * (L * 0.75 + e), b[1] + math.sin(ang - math.pi / 2) * (L * 0.75 + e))
        return [tip, l, r]
    for cor, e in (((255, 255, 255), 6), ((235, 20, 20), 0)):
        d.line(pts, fill=cor, width=esp + 2 * e, joint="curve")
        for p in (pts[0],):
            d.ellipse((p[0] - esp / 2 - e, p[1] - esp / 2 - e, p[0] + esp / 2 + e, p[1] + esp / 2 + e), fill=cor)
        d.polygon(ponta(e * 1.6), fill=cor)


def _legenda(img: Image.Image, texto: str, cx: int, y: int, tam: int, larg_max: int) -> None:
    if not texto:
        return
    d = ImageDraw.Draw(img)
    while tam > 20 and _fonte(EXTRA, tam).getlength(texto) > larg_max:
        tam -= 2
    f = _fonte(EXTRA, tam)
    d.text((cx - f.getlength(texto) / 2, y), texto, font=f, fill=(255, 255, 255), stroke_width=max(4, tam // 7), stroke_fill=(0, 0, 0))


def capa_longo(video: str, m: dict, out: str, ini: float, fim: float) -> str:
    W, H = 1280, 720
    main, sec = escolher_quadros(video, ini, fim, ini + m.get("capa_tempo", 0), m)
    if sec is not None:
        img = recorte(main, W, H, 0.72, 0.36, 0.56)
        iw, ih = 470, 300
        box = recorte(sec, iw, ih, 0.5, 0.45, 0.6)
        mask = Image.new("L", (iw, ih), 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, iw, ih), 22, fill=255)
        x0, y0 = 26, 62
        sombra = Image.new("RGBA", (iw + 60, ih + 60), (0, 0, 0, 0))
        ImageDraw.Draw(sombra).rounded_rectangle((30, 34, iw + 30, ih + 34), 26, fill=(0, 0, 0, 170))
        sombra = sombra.filter(ImageFilter.GaussianBlur(12))
        img.paste(sombra, (x0 - 30, y0 - 30), sombra)
        ImageDraw.Draw(img).rounded_rectangle((x0 - 6, y0 - 6, x0 + iw + 6, y0 + ih + 6), 26, fill=(255, 255, 255))
        img.paste(box, (x0, y0), mask)
        _legenda(img, m.get("capa_legenda", ""), x0 + iw // 2, 8, 40, iw + 30)
        seta(img, (x0 + iw - 40, y0 + 70), (x0 + iw + 150, y0 + 120), curva=-0.45, esp=18)
    else:
        # só quem fala: rosto bem grande à direita, fala curta no topo esquerdo com a seta apontando para o rosto
        img = recorte(main, W, H, 0.66, 0.37, 0.62)
        if m.get("capa_legenda"):
            _legenda(img, m["capa_legenda"], 300, 44, 50, 540)
            seta(img, (330, 130), (520, 235), curva=0.35, esp=18)
    _degrade(img, int(H * 0.50))
    linhas_texto(img, m["capa_linhas"], W - 50, H - 4, 150)
    img.save(out, quality=92)
    return out


def cartao_short(video: str, m: dict, out: str, ini: float, fim: float) -> str:
    """Cartão de abertura do Short (1080x1920), usado nos 2 a 4 s do gancho narrado."""
    W, H = 1080, 1920
    main, _ = escolher_quadros(video, ini, fim, ini + m.get("capa_tempo", 0), m)
    img = recorte(main, W, H, 0.5, 0.33, 0.30)
    _degrade(img, int(H * 0.50), 215)
    y = linhas_texto(img, m["capa_linhas"], W - 70, int(H * 0.86), 190)
    _legenda(img, m.get("capa_legenda", ""), W // 2, y - 90, 54, W - 120)
    img.save(out, quality=92)
    return out


if __name__ == "__main__":
    import sys, json
    m = {"capa_linhas": [[{"t": "RENAN", "cor": "amarelo"}, {"t": "EXPLICA", "cor": "branco"}], [{"t": "O ROMBO", "cor": "vermelho"}, {"t": "DE 2026", "cor": "branco"}]],
         "capa_legenda": "Ninguém fala disso!", "capa_tempo": 5}
    capa_longo(sys.argv[1], m, "/tmp/capa_longo.jpg", 0, float(sys.argv[2]))
    cartao_short(sys.argv[1], m, "/tmp/capa_short.jpg", 0, float(sys.argv[2]))
