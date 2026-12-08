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
        cands.append({"t": t, "fr": fr, "n_rostos": len(fs), "rosto": fs[0] if fs else None, "nota": (area * 40 + 0.2) * min(nit, 400) * perto, "hist": hist})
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
                         "1) principal: o número do quadro em que QUEM FALA aparece SOZINHO (nunca tela dividida com outra pessoa nem vídeo exibido) e de frente, com o rosto nítido, olhos abertos e a expressão mais forte "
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
    _ALT[:] = [c for c in finalistas if c is not main and c.get("n_rostos") == 1]   # reservas: só quadros com um rosto só
    return main, sec


_ALT: list = []


def de_terceiros(video: str) -> str:
    """Nome do veículo se o trecho é a transmissão de uma emissora/portal/podcast de terceiros (marca na tela); senão ''."""
    try:
        cap = cv2.VideoCapture(video)
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); qs = []
        for f in (0.08, 0.35, 0.65, 0.92):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * f)); ok, img = cap.read()
            if ok:
                qs.append(cv2.resize(img, (960, 540)))
        cap.release()
        if not qs:
            return ""
        folha = str(Path(video).with_suffix(".terceiros.jpg"))
        cv2.imwrite(folha, np.vstack([np.hstack(qs[:2]), np.hstack(qs[2:4])]) if len(qs) == 4 else qs[0])
        from llm import ask_json
        r = ask_json("Você confere direitos de imagem para um canal de cortes. Responda só JSON.",
                     "A imagem junta 4 quadros de um vídeo publicado no canal de um influenciador de musculação. Olhe as marcas na tela "
                     "(logotipo, tarja, cenário). O vídeo é a transmissão de um programa de EMISSORA DE TV/RÁDIO, PORTAL DE NOTÍCIAS ou PODCAST de "
                     "terceiros (Jovem Pan, CNN, Band, Globo, GloboNews, Record, SBT, RedeTV, Gazeta, UOL, Flow etc.)? Marca, estúdio ou podcast "
                     "do próprio influenciador não conta. Vídeo de terceiro exibido só num canto/janela enquanto a pessoa comenta também não conta.\n"
                     'JSON: {"terceiros": true|false, "veiculo": "nome ou vazio"}', images=[folha], temperature=0.1)
        return (str(r.get("veiculo") or "emissora") if r.get("terceiros") is True else "")
    except Exception as e:
        print(f"[capa] conferência de terceiros indisponível ({str(e)[:100]})", flush=True)
        return ""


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
    if c["rosto"]:                                          # onde o rosto ficou na imagem final (para a seta apontar para ele)
        k = W / cw
        c["rosto_out"] = (int((c["rosto"][0] - x0) * k), int((c["rosto"][1] - y0) * k), int(c["rosto"][2] * k), int(c["rosto"][3] * k))
    im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((W, H), Image.LANCZOS)
    im = ImageEnhance.Color(im).enhance(1.22); im = ImageEnhance.Contrast(im).enhance(1.1)
    return ImageEnhance.Sharpness(im).enhance(1.4)


def _fonte(path: str, size: int):
    return ImageFont.truetype(path, size)


def _duas_linhas(linhas: list[list[dict]], larg_max: int, tam_max: int) -> list[list[dict]]:
    """Texto ENORME sempre: uma linha comprida (que encolheria a letra) vira duas linhas equilibradas, mantendo as cores."""
    if len(linhas) != 1:
        return linhas
    pal = [{"t": w, "cor": s.get("cor", "branco")} for s in linhas[0] for w in s["t"].split()]
    f = _fonte(BLACK, tam_max)
    if len(pal) < 2 or f.getlength(" ".join(p["t"] for p in pal)) <= larg_max * 0.92:
        return linhas
    larg = lambda ps: f.getlength(" ".join(p["t"] for p in ps))
    k = min(range(1, len(pal)), key=lambda i: max(larg(pal[:i]), larg(pal[i:])))

    def junta(ps):
        out = []
        for p in ps:
            if out and out[-1]["cor"] == p["cor"]:
                out[-1]["t"] += " " + p["t"]
            else:
                out.append(dict(p))
        return out
    return [junta(pal[:k]), junta(pal[k:])]


def linhas_texto(img: Image.Image, linhas: list[list[dict]], larg_max: int, y_base: int, tam_max: int, entre: float = 1.02) -> int:
    """Desenha as linhas enormes (de baixo para cima a partir de y_base). Devolve o y do topo do bloco."""
    d = ImageDraw.Draw(img)
    linhas = _duas_linhas(linhas, larg_max, tam_max)
    if len(linhas) >= 2:
        tam_max = int(tam_max * 0.84)                       # bloco de 2 linhas não passa de ~45% da altura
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
    """Seta vermelha curva de p0 até p1: corpo que engrossa da cauda até a ponta, ponta larga com farpas, contorno branco
    e sombra. Desenhada em 4x e reduzida, para a borda sair lisa."""
    S = 4
    W, H = img.size
    P0, P1 = (p0[0] * S, p0[1] * S), (p1[0] * S, p1[1] * S)
    E = esp * S * 1.25                                    # espessura máxima do corpo
    mx, my = (P0[0] + P1[0]) / 2, (P0[1] + P1[1]) / 2
    dx, dy = P1[0] - P0[0], P1[1] - P0[1]
    c = (mx + dy * curva, my - dx * curva)
    bez = lambda t: ((1 - t) ** 2 * P0[0] + 2 * (1 - t) * t * c[0] + t * t * P1[0], (1 - t) ** 2 * P0[1] + 2 * (1 - t) * t * c[1] + t * t * P1[1])
    comp = sum(math.dist(bez(i / 40), bez((i + 1) / 40)) for i in range(40))
    Lc = min(E * 2.3, comp * 0.45)                         # comprimento da ponta
    t_fim = max(0.3, 1 - Lc / comp)                        # o corpo acaba onde a ponta começa
    N = 48
    esq, dir_ = [], []
    for i in range(N + 1):
        t = t_fim * i / N
        x, y = bez(t); x2, y2 = bez(min(1.0, t + 0.01))
        ang = math.atan2(y2 - y, x2 - x)
        w = E * (0.30 + 0.70 * (i / N) ** 0.8) / 2         # cauda fina, engrossa até a ponta
        esq.append((x + math.cos(ang + math.pi / 2) * w, y + math.sin(ang + math.pi / 2) * w))
        dir_.append((x + math.cos(ang - math.pi / 2) * w, y + math.sin(ang - math.pi / 2) * w))
    bx, by = bez(t_fim)
    ang = math.atan2(P1[1] - by, P1[0] - bx)
    larg = E * 1.45                                        # meia largura da ponta
    rec = Lc * 0.22                                        # farpas recuadas (ponta em "V")
    fe = (bx - math.cos(ang) * rec + math.cos(ang + math.pi / 2) * larg, by - math.sin(ang) * rec + math.sin(ang + math.pi / 2) * larg)
    fd = (bx - math.cos(ang) * rec + math.cos(ang - math.pi / 2) * larg, by - math.sin(ang) * rec + math.sin(ang - math.pi / 2) * larg)
    poli = esq + [fe, P1, fd] + dir_[::-1]
    mask = Image.new("L", (W * S, H * S), 0)
    dm = ImageDraw.Draw(mask)
    dm.polygon(poli, fill=255)
    r0 = E * 0.15
    dm.ellipse((P0[0] - r0, P0[1] - r0, P0[0] + r0, P0[1] + r0), fill=255)   # cauda arredondada
    caixa = [int(max(0, min(q[0] for q in poli) - 30 * S)), int(max(0, min(q[1] for q in poli) - 30 * S)),
             int(min(W * S, max(q[0] for q in poli) + 30 * S)), int(min(H * S, max(q[1] for q in poli) + 30 * S))]
    caixa = [caixa[0] // S * S, caixa[1] // S * S, -(-caixa[2] // S) * S, -(-caixa[3] // S) * S]
    m = mask.crop(caixa)
    borda = m.filter(ImageFilter.MaxFilter(2 * int(esp * S * 0.16) + 1))          # contorno branco
    sombra = borda.filter(ImageFilter.MaxFilter(2 * int(esp * S * 0.07) + 1)).filter(ImageFilter.GaussianBlur(esp * S * 0.22))
    tam = ((caixa[2] - caixa[0]) // S, (caixa[3] - caixa[1]) // S)
    red = lambda im: im.resize(tam, Image.LANCZOS)
    x0, y0 = caixa[0] // S, caixa[1] // S
    preto = Image.new("RGB", tam, (0, 0, 0))
    img.paste(preto, (x0 + int(esp * 0.2), y0 + int(esp * 0.3)), red(sombra).point(lambda v: int(v * 0.75)))
    img.paste(Image.new("RGB", tam, (255, 255, 255)), (x0, y0), red(borda))
    # vermelho com leve degradê (mais claro em cima) para dar volume
    grad = Image.new("RGB", tam)
    gd = ImageDraw.Draw(grad)
    for y in range(tam[1]):
        k = y / max(1, tam[1] - 1)
        gd.line([(0, y), (tam[0], y)], fill=(int(255 - 45 * k), int(48 - 36 * k), int(40 - 30 * k)))
    img.paste(grad, (x0, y0), red(m))


def _legenda(img: Image.Image, texto: str, cx: int, y: int, tam: int, larg_max: int) -> None:
    if not texto:
        return
    d = ImageDraw.Draw(img)
    while tam > 20 and _fonte(EXTRA, tam).getlength(texto) > larg_max:
        tam -= 2
    f = _fonte(EXTRA, tam)
    x = min(max(14, cx - f.getlength(texto) / 2), img.width - f.getlength(texto) - 14)
    d.text((x, y), texto, font=f, fill=(255, 255, 255), stroke_width=max(4, tam // 7), stroke_fill=(0, 0, 0))


def _monta_longo(main: dict, sec: dict | None, m: dict) -> Image.Image:
    W, H = 1280, 720
    if sec is not None:
        img = recorte(main, W, H, 0.72, 0.29, 0.50)
        iw, ih = 470, 290
        box = recorte(sec, iw, ih, 0.5, 0.45, 0.6)
        mask = Image.new("L", (iw, ih), 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, iw, ih), 22, fill=255)
        x0, y0 = 26, 70
        sombra = Image.new("RGBA", (iw + 60, ih + 60), (0, 0, 0, 0))
        ImageDraw.Draw(sombra).rounded_rectangle((30, 34, iw + 30, ih + 34), 26, fill=(0, 0, 0, 170))
        sombra = sombra.filter(ImageFilter.GaussianBlur(12))
        img.paste(sombra, (x0 - 30, y0 - 30), sombra)
        ImageDraw.Draw(img).rounded_rectangle((x0 - 6, y0 - 6, x0 + iw + 6, y0 + ih + 6), 26, fill=(255, 255, 255))
        img.paste(box, (x0, y0), mask)
        _legenda(img, m.get("capa_legenda", ""), x0 + iw // 2, 6, 48, iw + 60)
        r = main.get("rosto_out")
        px = min(x0 + iw + 190, (r[0] - 34) if r else x0 + iw + 190)          # a ponta para ANTES do rosto, na altura dele
        py = min(max((r[1] + r[3] // 2) if r else y0 + 150, y0 + 110), y0 + 240)
        if px >= x0 + iw + 100:
            seta(img, (x0 + iw + 8, y0 + 60), (px, py), curva=-0.42, esp=24)
    else:
        # só quem fala: rosto bem grande à direita, fala curta no topo esquerdo com a seta apontando para o rosto
        img = recorte(main, W, H, 0.66, 0.29, 0.52)
        if m.get("capa_legenda"):
            _legenda(img, m["capa_legenda"], 300, 44, 52, 560)
            r = main.get("rosto_out")
            px = (r[0] - 34) if r else 500                               # ponta colada no rosto, sem encostar nele
            py = min(max((r[1] + r[3] // 2) if r else 250, 190), 330)
            if px >= 400:
                seta(img, (290, 152), (min(px, 760), py), curva=0.24, esp=24)
    _degrade(img, int(H * 0.42))
    linhas_texto(img, m["capa_linhas"], W - 40, H - 4, 178)
    return img


def revisao_visual(arquivo: str, m: dict) -> tuple[bool, str]:
    """O Gemini olha a capa PRONTA como um espectador e reprova defeito visual. Sem Gemini, passa."""
    try:
        from llm import ask_json
        texto = " ".join(s["t"] for l in m.get("capa_linhas", []) for s in l)
        r = ask_json("Você é diretor de arte de thumbnails de YouTube (cortes de musculação e fitness). Avalie a imagem pronta com rigor. Responda só JSON.",
                     f"A capa deveria ter: o rosto de quem fala no vídeo grande e nítido (pode ser o dono do canal {m.get('fonte', '')} ou um convidado; NÃO tente reconhecer quem é a pessoa nem reprove por identidade); o texto enorme \"{texto}\" inteiro e legível na parte de baixo; "
                     f"a frase pequena \"{m.get('capa_legenda', '')}\" inteira no topo; uma seta vermelha; e, às vezes, um quadro menor com outra imagem do vídeo.\n"
                     "Reprove (ok=false) se: algum texto está cortado na borda ou ilegível; o texto grande cobre os olhos de quem fala; o rosto principal está "
                     "pequeno, cortado, borrado, de olhos fechados ou não aparece; há área grande vazia/lisa/cinza sem conteúdo; o quadro menor é ilegível, "
                     "confuso ou repete a mesma cena do fundo; a seta aponta para o nada ou cobre olhos, nariz ou boca (ponta perto da lateral do rosto ou do cabelo é o certo, não é defeito); a imagem parece montagem quebrada; "
                     "o rosto em destaque é de outra pessoa (tela dividida, vídeo exibido) e não de quem fala. A frase do topo repetir palavras do texto "
                     "grande NÃO é defeito. Texto grande sobre o queixo ou a boca é aceitável; sobre os olhos, não.\n"
                     'JSON: {"ok": true|false, "quadro_menor_ruim": true|false, "defeitos": "curto"}', images=[arquivo], temperature=0.1, forte=True)
        return (r.get("ok") is not False), ("quadro" if r.get("quadro_menor_ruim") else "") + " " + str(r.get("defeitos", ""))[:160]
    except Exception as e:
        return True, f"revisão visual indisponível ({str(e)[:80]})"


def capa_longo(video: str, m: dict, out: str, ini: float, fim: float) -> str:
    main, sec = escolher_quadros(video, ini, fim, ini + m.get("capa_tempo", 0), m)
    _monta_longo(main, sec, m).save(out, quality=92)
    ok, motivo = revisao_visual(out, m)
    if not ok and sec is not None:                         # 2a tentativa: layout simples, só o rosto grande de quem fala
        print(f"[capa] revisão visual reprovou ({motivo.strip()}); refaz sem o quadro menor", flush=True)
        _monta_longo(main, None, m).save(out, quality=92)
        ok, motivo = revisao_visual(out, m)
    for alt in list(_ALT)[:3]:                                # ainda ruim: tenta outros quadros em que só quem fala aparece
        if ok:
            break
        print(f"[capa] revisão visual reprovou ({motivo.strip()}); tenta outro quadro", flush=True)
        _monta_longo(alt, None, m).save(out, quality=92)
        ok, motivo = revisao_visual(out, m)
    m["capa_revisao"] = ("ok" if ok else "REPROVADA: " + motivo.strip())
    if not ok:
        print(f"[capa] revisão visual reprovou a capa final ({motivo.strip()})", flush=True)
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
