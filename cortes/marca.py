"""Marca do canal: baixa a foto de perfil ATUAL do canal (YouTube) e devolve o logo redondo usado como marca-d'água
queimada no canto superior direito de todo vídeo. Se o Victor trocar a foto no YouTube, os vídeos seguintes já saem com a nova."""
from __future__ import annotations
import io, sys
from pathlib import Path
import requests
from PIL import Image, ImageDraw
from comum import WORK, log

_cache: dict = {}


def foto(tam: int = 800) -> Image.Image | None:
    if "foto" in _cache:
        return _cache["foto"]
    try:
        import publicar
        ch = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                          headers=publicar._h(), timeout=30).json()["items"][0]
        url = ch["snippet"]["thumbnails"]["high"]["url"].split("=")[0] + f"=s{tam}-c-k-c0x00ffffff-no-rj"
        im = Image.open(io.BytesIO(requests.get(url, timeout=30).content)).convert("RGB")
    except Exception as e:
        log(f"[marca] não consegui baixar a foto do canal ({str(e)[:100]}); vídeo sai sem marca-d'água")
        im = None
    _cache["foto"] = im
    return im


def logo(lado: int, opacidade: float = 0.88) -> Image.Image | None:
    """Logo redondo RGBA (com aro branco fino), já no tamanho pedido."""
    im = foto()
    if im is None:
        return None
    S = 4
    g = im.resize((lado * S, lado * S), Image.LANCZOS).convert("RGBA")
    m = Image.new("L", (lado * S, lado * S), 0)
    ImageDraw.Draw(m).ellipse((0, 0, lado * S - 1, lado * S - 1), fill=int(255 * opacidade))
    aro = Image.new("RGBA", g.size, (0, 0, 0, 0))
    ImageDraw.Draw(aro).ellipse((0, 0, lado * S - 1, lado * S - 1), outline=(255, 255, 255, int(255 * opacidade)), width=max(4, lado * S // 28))
    g.putalpha(m); g.alpha_composite(aro)
    return g.resize((lado, lado), Image.LANCZOS)


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else WORK
    out.mkdir(parents=True, exist_ok=True)
    f = foto()
    if f is None:
        sys.exit("sem foto")
    f.save(out / "foto_canal.png")
    logo(240).save(out / "logo_240.png")
    print("ok", f.size)
