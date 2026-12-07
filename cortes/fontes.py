"""Acha vídeos novos nos canais de origem (RSS público) e pega dados + legenda automática de cada um (yt-dlp).

Roda no PC (executor próprio do GitHub): a partir dos servidores do GitHub o YouTube recusa o yt-dlp.
"""
from __future__ import annotations
import json, re, sys
from datetime import timedelta
from pathlib import Path
import requests
import shutil
JS = ["--js-runtimes", "node"] if shutil.which("node") else []
from comum import CFG, WORK, agora, de_iso, iso, ler, gravar, log, sh

RSS = "https://www.youtube.com/feeds/videos.xml?channel_id="


def rss(canal_id: str) -> list[dict]:
    r = requests.get(RSS + canal_id, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out = []
    for e in re.findall(r"<entry>(.*?)</entry>", r.text, re.S):
        vid = re.search(r"<yt:videoId>(.*?)</yt:videoId>", e)
        tit = re.search(r"<title>(.*?)</title>", e, re.S)
        pub = re.search(r"<published>(.*?)</published>", e)
        if vid and pub:
            out.append({"id": vid.group(1), "titulo": (tit.group(1) if tit else "").strip(), "publicado": pub.group(1)})
    return out


def palavras_json3(path: Path) -> list[dict]:
    """Legenda automática (json3) -> [{"t": seg, "w": palavra}] com o tempo de cada palavra."""
    d = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for ev in d.get("events", []):
        t0 = ev.get("tStartMs", 0)
        for s in ev.get("segs") or []:
            w = (s.get("utf8") or "").strip()
            if not w or w == "\n" or w.startswith("["):
                continue
            for i, p in enumerate(w.split()):
                out.append({"t": round((t0 + s.get("tOffsetMs", 0)) / 1000 + i * 0.01, 2), "w": p})
    out.sort(key=lambda x: x["t"])
    return out


def detalhes(vid: str) -> dict | None:
    """Dados do vídeo + legenda automática em português. None = ainda não dá (ao vivo, sem legenda, erro)."""
    base = WORK / f"src_{vid}"
    for f in WORK.glob(f"src_{vid}*"):
        f.unlink()
    r = sh([sys.executable, "-m", "yt_dlp", *JS, "--skip-download", "--write-auto-subs", "--write-subs", "--sub-langs", "pt.*",
            "--sub-format", "json3", "--write-info-json", "--no-warnings", "-o", str(base),
            f"https://www.youtube.com/watch?v={vid}"], timeout=300, check=False)
    info = Path(str(base) + ".info.json")
    if r.returncode != 0 or not info.exists():
        log(f"[fontes] {vid}: yt-dlp não leu ({(r.stderr or '')[-200:].strip()})")
        return None
    j = json.loads(info.read_text(encoding="utf-8"))
    subs = sorted(WORK.glob(f"src_{vid}*.json3"), key=lambda p: ("orig" not in p.name, len(p.name)))
    palavras = palavras_json3(subs[0]) if subs else []
    return {"duracao": j.get("duration") or 0, "ao_vivo": j.get("live_status") in ("is_live", "is_upcoming", "post_live"),
            "titulo": j.get("title") or "", "w": j.get("width") or 0, "h": j.get("height") or 0, "palavras": palavras}


def coletar() -> list[dict]:
    """Devolve os vídeos novos prontos para escolher momentos; atualiza data/vistos.json."""
    vistos = ler("vistos.json", {})
    limite = agora() - timedelta(hours=CFG["idade_max_h"])
    candidatos = []
    for f in CFG["fontes"]:
        try:
            itens = rss(f["id"])
        except Exception as e:
            log(f"[fontes] RSS de {f['nome']} falhou: {e}")
            continue
        for it in itens:
            st = vistos.get(it["id"], {}).get("status")
            if de_iso(it["publicado"]) < limite or st in ("escolhido", "pulado"):
                continue
            candidatos.append({**it, "fonte": f})
    candidatos.sort(key=lambda x: (-x["fonte"].get("peso", 1), x["publicado"]), reverse=False)
    candidatos.sort(key=lambda x: x["publicado"], reverse=True)
    prontos = []
    for it in candidatos[: CFG["videos_por_rodada"] * 2]:
        if len(prontos) >= CFG["videos_por_rodada"]:
            break
        v = vistos.setdefault(it["id"], {"visto_em": iso(agora())})
        v.update(titulo=it["titulo"], fonte=it["fonte"]["nome"], publicado=it["publicado"])
        d = detalhes(it["id"])
        if d is None:
            v["status"] = "aguardando"
            continue
        if d["duracao"] < CFG["duracao_min_fonte_s"] or (d["h"] > d["w"] > 0):
            v["status"] = "pulado"; v["motivo"] = "curto ou vertical (não se recorta Short dos outros)"
            continue
        if d["ao_vivo"] or len(d["palavras"]) < 200:
            v["status"] = "aguardando"; v["motivo"] = "ao vivo ou legenda automática ainda não saiu"
            continue
        prontos.append({**it, **d})
        log(f"[fontes] novo: {it['fonte']['nome']} | {it['titulo'][:70]} | {d['duracao']}s | {len(d['palavras'])} palavras")
    gravar("vistos.json", vistos)
    return prontos
