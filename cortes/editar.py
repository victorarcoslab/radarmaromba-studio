"""Edição transformadora de um trecho baixado: corta silêncios (jump cuts), alterna zooms no rosto, legenda animada
palavra a palavra, faixa de contexto, crédito da fonte, cartão final. Sem abertura narrada: começa direto na fala.
Short = 1080x1920 recortado no rosto; longo = 1920x1080."""
from __future__ import annotations
import json, re, statistics
from pathlib import Path
import cv2
from PIL import Image, ImageDraw, ImageFont
from comum import CFG, WORK, FONTES_DIR, log, sh
import capa as K

FPS = 30
ENC = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k"]


def duracao(p) -> float:
    return float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).stdout.strip())


def dims(p) -> tuple[int, int]:
    w, h = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", p]).stdout.strip().split(",")[:2]
    return int(w), int(h)


def silencios(src, a: float, b: float, minimo: float) -> list[tuple[float, float]]:
    r = sh(["ffmpeg", "-hide_banner", "-ss", a, "-t", b - a, "-i", src, "-vn", "-af", f"silencedetect=noise=-33dB:d={minimo}", "-f", "null", "-"], check=False)
    ini = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    fim = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", r.stderr)]
    return [(a + max(0, s), a + e) for s, e in zip(ini, fim + [b - a] * (len(ini) - len(fim)))]


def ajuste_fino(src, a: float, b: float) -> tuple[float, float]:
    """Encosta o início e o fim do corte na pausa real da fala (o tempo da legenda automática erra alguns décimos):
    começa logo depois do silêncio que antecede a primeira frase e termina quando a última frase acaba de soar."""
    total = duracao(src)
    x0, x1 = max(0.0, a - 1.3), min(total, b + 1.6)
    sil = silencios(src, x0, x1, 0.22)
    ini = [e for s_, e in sil if a - 1.3 <= e <= a + 0.35]
    if ini:
        a = max(0.0, min(ini, key=lambda e: abs(e - a)) - 0.07)
    fim = [s_ for s_, e in sil if b - 0.45 <= s_ <= b + 1.5 and e - s_ >= 0.22]
    if fim:
        b = min(total - 0.03, min(fim, key=lambda s_: abs(s_ - b)) + 0.18)
    return a, b


def trechos(src, a: float, b: float, tipo: str, palavras_t: list[float]) -> list[dict]:
    """Intervalos que ficam (tempo da fonte), já com o nível de zoom de cada um."""
    curto = tipo == "short"
    sil = silencios(src, a, b, 0.42 if curto else 0.85)
    fica, t = [], a
    for s, e in sil:
        if s - t > 0.25:
            fica.append([t, min(b, s + 0.10)])
        t = max(t, e - 0.12)
    if b - t > 0.25:
        fica.append([t, b])
    if not fica:
        fica = [[a, b]]
    # trecho comprido sem pausa: divide numa palavra para poder trocar o zoom
    maxi = 5.5 if curto else 16.0
    partes = []
    for x, y in fica:
        while y - x > maxi * 1.4:
            alvo = x + maxi
            cand = [w for w in palavras_t if x + maxi * 0.6 < w < min(y - 1.5, x + maxi * 1.3)]
            corte = min(cand, key=lambda w: abs(w - alvo)) - 0.05 if cand else alvo
            partes.append([x, corte]); x = corte
        partes.append([x, y])
    niveis = [1.0, 1.15, 1.06] if curto else [1.0, 1.09]
    troca_min = 2.4 if curto else 8.0
    out, nivel, desde = [], 0, 0.0
    for x, y in partes:
        if out and desde >= troca_min:
            nivel = (nivel + 1) % len(niveis); desde = 0.0
        out.append({"a": round(x, 3), "b": round(y, 3), "z": niveis[nivel]})
        desde += y - x
    # no máximo ~170 pedaços: junta os menores com o vizinho
    while len(out) > 170:
        i = min(range(1, len(out)), key=lambda k: out[k]["b"] - out[k]["a"])
        out[i - 1]["b"] = out[i]["b"]; del out[i]
    return out


def rosto_por_trecho(src, segs: list[dict], passo: float) -> None:
    """Centro do maior rosto em cada trecho (mediana das amostras); sem rosto = herda o anterior / centro."""
    cap = cv2.VideoCapture(str(src))
    W, H = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    ultimo = (W / 2, H * 0.42, H * 0.3)
    for s in segs:
        xs, ys, hs = [], [], []
        t = s["a"] + 0.15
        while t < s["b"] and len(xs) < 4:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, fr = cap.read()
            if ok:
                f = K.rostos(fr)
                if f:
                    x, y, w, h = f[0]
                    xs.append(x + w / 2); ys.append(y + h / 2); hs.append(h)
            t += max(passo, (s["b"] - s["a"]) / 3)
        if xs:
            novo = (statistics.median(xs), statistics.median(ys), statistics.median(hs))
            # mesma pessoa parada: mantém o enquadramento (evita tremedeira entre cortes)
            ultimo = ultimo if abs(novo[0] - ultimo[0]) < W * 0.04 and abs(novo[1] - ultimo[1]) < H * 0.05 else novo
        s["cx"], s["cy"], s["fh"] = ultimo
    cap.release()


def recorte_ff(s: dict, W: int, H: int, tipo: str) -> str:
    if tipo == "short":
        bw, bh = H * 9 / 16, H
        if bw > W:
            bw, bh = W, W * 16 / 9
        ow, oh = CFG["short"]["w"], CFG["short"]["h"]
        cy = s["cy"] + s["fh"] * 0.9          # rosto no terço de cima
    else:
        bw, bh = W, H
        ow, oh = CFG["longo"]["w"], CFG["longo"]["h"]
        cy = s["cy"] + s["fh"] * 0.25
    cw, ch = bw / s["z"], bh / s["z"]
    x = min(max(0, s["cx"] - cw / 2), W - cw); y = min(max(0, cy - ch / 2), H - ch)
    return f"crop={int(cw) // 2 * 2}:{int(ch) // 2 * 2}:{int(x)}:{int(y)},scale={ow}:{oh}:flags=lanczos,setsar=1"


def gancho(c: dict, pal_src: list[dict], a: float, b: float) -> tuple[float, float] | None:
    """Tempo (na fonte) da frase mais forte escolhida pelo Gemini, para abrir o Short. None se não achar ou se ela já abre o corte."""
    import escolher as E
    frase = c.get("gancho_frase") or ""
    if len(frase.split()) < 4 or len(pal_src) < 10:
        return None
    i0 = E.ancora(pal_src, frase, (a + b) / 2, False, janela=(b - a) + 5)
    i1 = E.ancora(pal_src, frase, (a + b) / 2, True, janela=(b - a) + 5)
    if i0 is None or i1 is None or i1 < i0:
        return None
    ga = max(a, pal_src[i0]["t"] - 0.08)
    gb = (pal_src[i1 + 1]["t"] - 0.04) if i1 + 1 < len(pal_src) else min(b, pal_src[i1]["t"] + 0.6)
    gb = min(gb, pal_src[i1]["t"] + 0.9, b)
    if ga - a < 3.0 or not (1.5 <= gb - ga <= 6.0):         # a frase já está no começo ou ficou longa/curta demais
        return None
    return round(ga, 3), round(gb, 3)


def _f(nome: str, tam: int):
    return ImageFont.truetype(str(FONTES_DIR / nome), tam)


def sobreposicao(c: dict, out: Path) -> None:
    """PNG transparente fixo: faixa de contexto no topo, crédito da fonte e a marca-d'água do canal no canto superior direito."""
    curto = c["tipo"] == "short"
    W, H = (CFG["short"]["w"], CFG["short"]["h"]) if curto else (CFG["longo"]["w"], CFG["longo"]["h"])
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    lado, mg = (96, 34) if curto else (84, 30)
    try:
        import marca
        lg = marca.marca_dagua(lado, CFG["canal"]["nome"], str(FONTES_DIR / "Montserrat-ExtraBold.ttf"), CFG.get("marca_opacidade", 0.5))
    except Exception as e:
        log(f"[editar] marca-d'água falhou: {str(e)[:120]}"); lg = None
    topo_marca = 150 if curto else mg
    if lg is not None:
        im.alpha_composite(lg, (W - lg.width - mg, topo_marca))
    txt = (c.get("contexto") or "").upper()
    base = 150 if curto else 44
    if txt:
        tam = 58 if curto else 44
        larg_max = (W - 120) if curto else W * 0.55
        f = _f("Montserrat-Black.ttf", tam)
        px, py = 34, 20
        while f.getlength(txt) + 2 * px > larg_max and tam > 26:
            tam -= 2; f = _f("Montserrat-Black.ttf", tam)
        tw = f.getlength(txt)
        x0 = (W - tw) / 2 - px if curto else 48
        y0 = (topo_marca + lado + 24) if curto else 44           # no Short a faixa fica logo abaixo da marca-d'água
        d.rounded_rectangle((x0, y0, x0 + tw + 2 * px, y0 + tam + 2 * py + 6), 22, fill=(0, 0, 0, 215))
        d.rounded_rectangle((x0, y0, x0 + 14, y0 + tam + 2 * py + 6), 7, fill=(255, 230, 0, 255))
        d.text((x0 + px + 6, y0 + py - 4), txt, font=f, fill=(255, 255, 255, 255))
        base = y0 + tam + 2 * py + 6
    im.save(out)                                            # crédito da fonte fica na descrição e no cartão final


def _ass_t(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def legenda_ass(c: dict, palavras: list[dict], total: float, out: Path) -> None:
    """Legenda animada: grupos de até 3 palavras, a palavra falada fica amarela e maior."""
    curto = c["tipo"] == "short"
    W, H = (CFG["short"]["w"], CFG["short"]["h"]) if curto else (CFG["longo"]["w"], CFG["longo"]["h"])
    tam, margem, maxc, maxw = (92, 520, 20, 3) if curto else (58, 70, 34, 5)
    cab = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
           f"Style: L,Montserrat Black,{tam},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,{8 if curto else 5},3,2,60,60,{margem},1\n\n"
           "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    grupos, g = [], []
    for i, p in enumerate(palavras):
        fim_fala = len(g) and p["t"] - g[-1]["t"] > 0.9
        if g and (len(g) >= maxw or len(" ".join(x["w"] for x in g)) + len(p["w"]) + 1 > maxc or fim_fala):
            grupos.append(g); g = []
        g.append(p)
    if g:
        grupos.append(g)
    ev = []
    for gi, g in enumerate(grupos):
        fim_g = min(grupos[gi + 1][0]["t"] if gi + 1 < len(grupos) else total, g[-1]["t"] + 1.6, total)
        for wi, p in enumerate(g):
            a = p["t"]; b = g[wi + 1]["t"] if wi + 1 < len(g) else fim_g
            if b - a < 0.02:
                continue
            partes = []
            for k, q in enumerate(g):
                w = q["w"].upper().replace("{", "").replace("}", "")
                partes.append(("{\\c&H00E6FF&\\fscx108\\fscy108}" + w + "{\\c&HFFFFFF&\\fscx100\\fscy100}") if k == wi else w)
            pop = "{\\fscx92\\fscy92\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            ev.append(f"Dialogue: 0,{_ass_t(a)},{_ass_t(b)},L,,0,0,0,,{pop}{' '.join(partes)}")
    out.write_text(cab + "\n".join(ev) + "\n", encoding="utf-8")


def cartao_final(c: dict, out: Path) -> None:
    curto = c["tipo"] == "short"
    W, H = (CFG["short"]["w"], CFG["short"]["h"]) if curto else (CFG["longo"]["w"], CFG["longo"]["h"])
    im = Image.new("RGB", (W, H), (12, 12, 14)); d = ImageDraw.Draw(im)
    linhas = [("VÍDEO COMPLETO", "Montserrat-Black.ttf", 84 if curto else 96, (255, 230, 0)),
              (f"no canal {c['fonte']}", "Montserrat-ExtraBold.ttf", 50 if curto else 56, (255, 255, 255)),
              ("link na descrição", "Montserrat-ExtraBold.ttf", 44 if curto else 48, (190, 190, 190))]
    y = H * 0.40
    for t, fn, tam, cor in linhas:
        f = _f(fn, tam)
        while f.getlength(t) > W - 100 and tam > 24:
            tam -= 2; f = _f(fn, tam)
        d.text(((W - f.getlength(t)) / 2, y), t, font=f, fill=cor); y += tam * 1.5
    im.save(out, quality=92)


def still_video(img: Path, audio: Path | None, dur: float, out: Path, W: int, H: int, zoom: bool) -> None:
    vf = (f"scale={W * 2}:{H * 2},zoompan=z='1+0.0009*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}" if zoom
          else f"scale={W}:{H}") + ",setsar=1"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", FPS, "-t", f"{dur:.2f}", "-i", img]
    cmd += (["-i", audio] if audio else ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=48000:cl=stereo"])
    cmd += ["-vf", vf, "-af", "apad", "-t", f"{dur:.2f}", "-preset", "veryfast", "-crf", "18", *ENC, out]
    sh(cmd)


def editar(c: dict, src: Path) -> dict:
    """Devolve {"video": mp4 final, "capa": jpg, "duracao": s}."""
    tipo = c["tipo"]; curto = tipo == "short"
    W, H = dims(src)
    ow, oh = (CFG["short"]["w"], CFG["short"]["h"]) if curto else (CFG["longo"]["w"], CFG["longo"]["h"])
    wd = WORK / c["clip"]; wd.mkdir(parents=True, exist_ok=True)
    folga = c.get("folga_ini", 1.0)
    a, b = folga, min(duracao(src) - 0.05, folga + (c["fim"] - c["inicio"]))
    a, b = ajuste_fino(src, a, b)
    pal_src = [{"t": p["t"] + folga, "w": p["w"]} for p in c.get("palavras", [])]
    segs = trechos(src, a, b, tipo, [p["t"] for p in pal_src])
    rosto_por_trecho(src, segs, 1.0 if curto else 3.0)
    g = gancho(c, pal_src, a, b) if curto else None
    if g:                                                    # Short abre com a frase mais forte (fala e rosto já no 1º quadro)
        gs = {"a": g[0], "b": g[1], "z": 1.22}
        rosto_por_trecho(src, [gs], 0.5)
        segs = [gs] + segs
        log(f"[editar] {c['clip']}: gancho de {g[1] - g[0]:.1f} s na abertura")
    # 1) cada pedaço recortado e com zoom; depois junta sem recodificar
    lista, mapa, t_novo = [], [], 0.0
    for i, s in enumerate(segs):
        d = s["b"] - s["a"]
        p = wd / f"s{i:03d}.mp4"
        sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s['a']:.3f}", "-t", f"{d:.3f}", "-i", src, "-vf", recorte_ff(s, W, H, tipo) + f",fps={FPS}",
            "-af", f"afade=t=in:d=0.012,afade=t=out:st={max(0, d - 0.015):.3f}:d=0.015,aresample=48000", "-preset", "veryfast", "-crf", "17", *ENC, p])
        real = duracao(p)
        mapa.append((s["a"], s["b"], t_novo)); t_novo += real
        lista.append(f"file '{p.name}'")
    (wd / "lista.txt").write_text("\n".join(lista))
    corpo = wd / "corpo.mp4"
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", wd / "lista.txt", "-c", "copy", corpo])
    total = duracao(corpo)
    log(f"[editar] {c['clip']}: corpo de {total:.0f} s em {len(segs)} pedaços; montando")
    # 2) legenda no tempo novo
    pal = []
    for p in pal_src:
        for x, y, tn in mapa:                                  # sem break: a frase do gancho aparece na abertura e no lugar dela
            if x - 0.05 <= p["t"] <= y + 0.05:
                pal.append({"t": round(min(total, tn + max(0, p["t"] - x)), 2), "w": p["w"]})
    pal.sort(key=lambda p: p["t"])
    legenda_ass(c, pal, total, wd / "legenda.ass")
    sobreposicao(c, wd / "sobre.png")
    # 3) capa / cartão de abertura + gancho narrado
    capa = wd / "capa.jpg"
    K.capa_longo(str(src), c, str(capa), a, b)
    d_abre = 0.0                                             # sem abertura narrada: o vídeo começa direto na fala (pedido do Victor, 08/12)
    cartao_final(c, wd / "final.jpg")
    still_video(wd / "final.jpg", None, 2.2 if curto else 4.0, wd / "fim.mp4", ow, oh, False)
    # 4) montagem final: abertura + corpo (legenda + faixa) + cartão final, áudio nivelado
    final = wd / f"{c['clip']}.mp4"
    fc = ("[0:v][2:v]overlay=0:0,ass=legenda.ass:fontsdir=fontes[b];"
          "[b][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a0];[a0]loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    link = wd / "fontes"
    if not link.exists():
        link.symlink_to(FONTES_DIR, target_is_directory=True)
    import subprocess
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "corpo.mp4", "-i", "fim.mp4", "-i", "sobre.png",
                        "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-preset", "veryfast" if not curto else "medium",
                        "-crf", "20", "-movflags", "+faststart", *ENC, final.name], cwd=wd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("montagem falhou: " + r.stderr[-800:])
    for p in wd.glob("s[0-9]*.mp4"):
        p.unlink()
    info = {"video": str(final), "capa": str(capa), "duracao": round(duracao(final), 1), "cortes": len(segs), "abertura_s": round(d_abre, 1)}
    log(f"[editar] {c['clip']}: {info['duracao']} s, {len(segs)} pedaços, abertura {info['abertura_s']} s")
    return info
