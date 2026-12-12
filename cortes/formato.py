"""Formato de corte APROVADO pelo Victor em 10/12 (amostra missao_corte_renan_v2_so_legenda.mp4):
só a pessoa em tela cheia, resolução cheia do original, SEM zoom, SEM inserts, SEM texto na tela além da legenda;
legenda pequena palavra por palavra no tempo da fala (fade curto suave, palavra falada em amarelo); marca-d'água fraca
do canal no canto superior direito; áudio -14 LUFS com pico -3 dB. Short = 1080x1920 (rosto enquadrado por tomada,
sem câmera nadando; ver enquadrar.py: foca em quem fala e mostra o quadro inteiro quando o recorte cortaria o cenário);
longo = 1920x1080 (quadro inteiro, sem esticar).
Victor 12/12: vídeos LONGOS saem SEM legenda queimada (nem o degradê dela); Shorts seguem com a legenda."""
from __future__ import annotations
import json, subprocess
from pathlib import Path
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont
from comum import CFG, FONTES_DIR, log

FPS = 30
YEL = (255, 214, 0); WHITE = (255, 255, 255)
SHARP = np.array([[0, -0.25, 0], [-0.25, 2, -0.25], [0, -0.25, 0]], np.float32)


def _F(sz: int, peso: str = "ExtraBold"):
    return ImageFont.truetype(str(FONTES_DIR / f"Montserrat-{peso}.ttf"), sz)


def _dims(src) -> tuple[int, int]:
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(src)],
                       capture_output=True, text=True, check=True).stdout.strip().split(",")
    return int(o[0]), int(o[1])


def _timg(txt: str, font, fill, stroke: int):
    b = font.getbbox(txt, stroke_width=stroke)
    im = Image.new("RGBA", (b[2] - b[0] + 6, b[3] - b[1] + 6), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((-b[0] + 3, -b[1] + 3), txt, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))
    return im


def _grupos(words: list[dict]) -> list[list[dict]]:
    """Blocos de até 3 palavras (14 letras), quebrando em pausa e em pontuação, como na amostra aprovada."""
    out, cur = [], []
    for w in words:
        if cur and (len(cur) == 3 or w["t"] - cur[-1]["f"] > 0.35 or len("".join(x["w"] for x in cur)) > 14):
            out.append(cur); cur = []
        cur.append(w)
        if w["w"][-1:] in ".,?!":
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


class Legenda:
    def __init__(self, words: list[dict], dur: float, W: int, curto: bool):
        self.g = _grupos(words); self.dur = dur; self.W = W
        self.font = _F(58 if curto else 50); self.stroke = 6 if curto else 5
        self.y = 1380 if curto else 940
        self.maxw = 940 if curto else 1500
        self.cache: dict = {}

    def _img(self, txt, cor):
        k = (txt, cor)
        if k not in self.cache:
            self.cache[k] = _timg(txt, self.font, cor, self.stroke)
        return self.cache[k]

    def desenha(self, cv: Image.Image, t: float) -> None:
        for i, c in enumerate(self.g):
            fim = self.g[i + 1][0]["t"] if i + 1 < len(self.g) else self.dur
            fim = min(fim, c[-1]["f"] + 0.6)
            if c[0]["t"] <= t < fim:
                break
        else:
            return
        p = max(0.0, min(1.0, (t - c[0]["t"]) / 0.16)); p = p * p * (3 - 2 * p)
        ims = []
        for w in c:
            ativa = w["t"] <= t < max(w["f"], w["t"] + 0.12)
            ims.append(self._img(w["w"].upper().strip(",.:;"), YEL if ativa else WHITE))
        gap = 16; tw = sum(i.width for i in ims) + gap * (len(ims) - 1)
        s = min(1.0, self.maxw / tw); x = self.W / 2 - tw * s / 2
        for im in ims:
            if s != 1:
                im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
            if p < 1:
                im = im.copy(); im.putalpha(im.split()[3].point(lambda v: int(v * p)))
            cv.alpha_composite(im, (int(x), int(self.y + 14 * (1 - p) - im.height / 2)))
            x += im.width + gap * s


def _marca(curto: bool) -> Image.Image | None:
    try:
        import marca
        return marca.marca_dagua(78, CFG["canal"]["nome"], str(FONTES_DIR / "Montserrat-ExtraBold.ttf"), CFG.get("marca_opacidade", 0.5))
    except Exception as e:
        log(f"[formato] marca-d'água indisponível: {str(e)[:100]}")
        return None


def _degrade(W: int, H: int, curto: bool) -> Image.Image:
    g = np.zeros((H, W, 4), np.uint8)
    ini = 1150 if curto else 700
    for yy in range(ini, H):
        g[yy, :, 3] = min(255, int((yy - ini) / (600 if curto else 380) * 110))
    return Image.fromarray(g, "RGBA")


def render_trecho(src, a: float, b: float, words: list[dict], tipo: str, out: Path) -> float:
    """Renderiza [a, b] da fonte (só vídeo) no formato aprovado. words com t/f em tempo da fonte."""
    curto = tipo == "short"
    SW, SH = _dims(src)
    W, H = (1080, 1920) if curto else (1920, 1080)
    dur = b - a
    pal = [{"t": w["t"] - a, "f": min(w.get("f", w["t"] + 0.35), b) - a, "w": w["w"]} for w in words if a - 0.05 <= w["t"] < b]
    leg = Legenda(pal, dur, W, curto) if curto else None          # longo sai sem legenda (Victor 12/12)
    wm = _marca(curto); deg = _degrade(W, H, curto) if curto else None
    pl = None
    if curto:
        import enquadrar
        pl = enquadrar.plano(src, a, dur, FPS, W, H)
        log(f"[formato] enquadramento: {sum(p['modo'] == 'inteiro' for p in pl) * 100 // max(1, len(pl))}% quadro inteiro, "
            f"{len({(round(p.get('cx', 0)), round(p.get('cy', 0))) for p in pl if p['modo'] == 'recorte'})} posições de recorte")
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-i", str(src), "-t", f"{dur:.3f}", "-r", str(FPS),
                           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-profile:v", "high", str(out)],
                          stdin=subprocess.PIPE)
    n = 0; tam = SW * SH * 3
    while True:
        buf = rd.stdout.read(tam)
        if len(buf) < tam:
            break
        f = np.frombuffer(buf, np.uint8).reshape(SH, SW, 3)
        if curto:
            p = pl[min(n, len(pl) - 1)]
            if p["modo"] == "recorte":
                img = enquadrar.recorte(f, p, W, H)
                img = cv2.filter2D(img, -1, SHARP)                   # nitidez leve no ampliado
            else:                                                    # cenário inteiro, sem cortar nada
                img = enquadrar.inteiro(f, W, H, y_centro=H * 0.40)
        elif abs(SW / SH - W / H) > 0.02:                            # longo de fonte que não é 16:9: não estica
            img = enquadrar.inteiro(f, W, H)
        else:
            img = f if (SW, SH) == (W, H) else cv2.resize(f, (W, H), interpolation=cv2.INTER_LANCZOS4)
        cv = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).convert("RGBA")
        if leg is not None:
            cv.alpha_composite(deg)
            leg.desenha(cv, n / FPS)
        if wm is not None:
            cv.alpha_composite(wm, (W - wm.width - 28, 36))
        wr.stdin.write(cv.convert("RGB").tobytes())
        n += 1
    rd.stdout.close(); rd.wait()
    wr.stdin.close(); wr.wait()
    if wr.returncode != 0 or n == 0:
        raise RuntimeError(f"render do trecho falhou ({n} quadros)")
    return n / FPS


def audio(src, partes: list[tuple[float, float]], out: Path) -> None:
    """Junta o áudio dos trechos e nivela em 2 passos: -14 LUFS, pico real -3 dB (como a amostra aprovada)."""
    filt = "".join(f"[0:a]atrim={x:.3f}:{y:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st={max(0, y - x - 0.03):.3f}:d=0.03[a{i}];"
                   for i, (x, y) in enumerate(partes))
    filt += "".join(f"[a{i}]" for i in range(len(partes))) + f"concat=n={len(partes)}:v=0:a=1[c]"
    tmp = out.with_suffix(".raw.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter_complex", filt, "-map", "[c]", "-ar", "48000", "-ac", "2", str(tmp)], check=True)
    m = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(tmp), "-af", "loudnorm=I=-14:TP=-3:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    js = json.loads(m[m.rfind("{"):m.rfind("}") + 1])
    af = (f"loudnorm=I=-14:TP=-3:LRA=11:measured_I={js['input_i']}:measured_TP={js['input_tp']}:measured_LRA={js['input_lra']}:"
          f"measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true,alimiter=limit=0.70:level=false")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-af", af, "-ar", "48000", str(out)], check=True)
    tmp.unlink(missing_ok=True)


def montar(src, partes: list[tuple[float, float]], words: list[dict], tipo: str, wd: Path, final: Path) -> float:
    vids = []
    for i, (x, y) in enumerate(partes):
        p = wd / f"p{i}.mp4"; render_trecho(src, x, y, words, tipo, p); vids.append(p)
    (wd / "lista_p.txt").write_text("\n".join(f"file '{p.name}'" for p in vids))
    audio(src, partes, wd / "audio.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(wd / "lista_p.txt"), "-i", str(wd / "audio.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(final)],
                   check=True)
    for p in vids:
        p.unlink(missing_ok=True)
    return sum(y - x for x, y in partes)
