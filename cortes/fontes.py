"""Acha vídeos novos nos canais de origem (RSS público) e baixa o áudio de cada um (yt-dlp) para transcrever na nuvem.
A legenda automática do YouTube devolve 429 mesmo no PC (testado em 2026-12-07), por isso a transcrição é nossa.

Roda no PC (executor próprio do GitHub): a partir dos servidores do GitHub o YouTube recusa o yt-dlp.
"""
from __future__ import annotations
import json, re, sys
from datetime import timedelta
from pathlib import Path
import requests
import shutil
JS = ["--js-runtimes", "node"] if shutil.which("node") else []
from comum import CFG, WORK, BAIXADOS, agora, de_iso, iso, ler, gravar, log, sh, ffmpeg_bin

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
    """Dados do vídeo (sem baixar nada). None = ainda não dá (ao vivo marcado, erro)."""
    base = WORK / f"src_{vid}"
    for f in WORK.glob(f"src_{vid}*"):
        f.unlink()
    r = sh([sys.executable, "-m", "yt_dlp", *JS, "--skip-download", "--write-info-json", "--no-warnings", "-o", str(base),
            f"https://www.youtube.com/watch?v={vid}"], timeout=300, check=False)
    info = Path(str(base) + ".info.json")
    if not info.exists():
        log(f"[fontes] {vid}: yt-dlp não leu ({(r.stderr or '')[-200:].strip()})")
        return None
    j = json.loads(info.read_text(encoding="utf-8"))
    return {"duracao": j.get("duration") or 0, "ao_vivo": j.get("live_status") in ("is_live", "is_upcoming", "post_live"),
            "titulo": j.get("title") or "", "w": j.get("width") or 0, "h": j.get("height") or 0}


def baixar_audio(vid: str) -> bool:
    """Áudio mais leve do vídeo inteiro, para a transcrição com tempo por palavra (feita na nuvem)."""
    out = BAIXADOS / f"audio_{vid}.m4a"
    r = sh([sys.executable, "-m", "yt_dlp", *JS, "-f", "wa[language^=pt][ext=m4a]/wa[language^=pt]/wa[format_note*=original]/wa[ext=m4a]/wa/ba", "--no-warnings", "--no-part", "--ffmpeg-location", ffmpeg_bin(),
            "-o", str(out), f"https://www.youtube.com/watch?v={vid}"], timeout=1800, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 100_000:
        for f in BAIXADOS.glob(f"audio_{vid}*"):
            f.unlink()
        log(f"[fontes] {vid}: áudio não baixou ({(r.stderr or '')[-200:].strip()})")
        return False
    return True


def coletar() -> None:
    """Acha vídeos novos e baixa o áudio de cada um; atualiza data/vistos.json (status "audio")."""
    vistos = ler("vistos.json", {})
    rf = CFG.get("refazer") or {}                         # pedido manual: reprocessar vídeos já vistos (uma vez por número)
    if rf.get("videos"):
        fila = ler("fila.json", [])
        for vid in rf["videos"]:
            v = vistos.get(vid)
            if v and v.get("refeito") != rf.get("n"):
                v.update(status="novo", refeito=rf.get("n")); v.pop("tentativas", None)
                fila = [c for c in fila if c.get("video") != vid or (c.get("status") == "postado" and not rf.get("tudo"))]
                log(f"[fontes] {vid}: volta para a fila a pedido (refazer {rf.get('n')})")
        gravar("fila.json", fila); gravar("vistos.json", vistos)
    limite = agora() - timedelta(hours=CFG["idade_max_h"])
    import referencias
    fontes_nome = {f["nome"]: f for f in CFG["fontes"]}
    prioridade = []
    for vid, rs in sorted(referencias.pendentes_por_video().items(), key=lambda kv: -max(r["views"] for r in kv[1])):
        v = vistos.get(vid, {})
        if v.get("status") in ("escolhido", "pulado"):          # já transcrito antes: volta para refazer o trecho de sucesso
            if v.get("status") == "pulado" and v.get("motivo", "").startswith(("curto", "longo demais")):
                referencias.marcar(vid, "impossivel"); continue
            v["status"] = "novo"
        f = fontes_nome.get(rs[0].get("fonte"))
        if f:
            prioridade.append({"id": vid, "titulo": rs[0].get("original_titulo") or "", "publicado": rs[0].get("original_publicado") or iso(agora()), "fonte": f})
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
    # mais novos primeiro, alternando os canais de origem para não gastar a rodada num canal só
    candidatos.sort(key=lambda x: x["publicado"], reverse=True)
    por_fonte: dict = {}
    for c in candidatos:
        por_fonte.setdefault(c["fonte"]["id"], []).append(c)
    ordem = list(prioridade)
    while any(por_fonte.values()):
        for k in list(por_fonte):
            if por_fonte[k]:
                ordem.append(por_fonte[k].pop(0))
    prontos, segundos = 0, 0
    vistos_ids = set()
    ordem = [x for x in ordem if not (x["id"] in vistos_ids or vistos_ids.add(x["id"]))]
    for it in ordem[: CFG["videos_por_rodada"] * 3]:
        if prontos >= CFG["videos_por_rodada"] or segundos >= CFG["audio_max_s_rodada"]:
            break
        v = vistos.setdefault(it["id"], {"visto_em": iso(agora())})
        v.update(titulo=it["titulo"], fonte=it["fonte"]["nome"], fonte_id=it["fonte"]["id"], publicado=it["publicado"])
        d = detalhes(it["id"])
        if d is None or d["ao_vivo"]:
            v["status"] = "aguardando"; v["motivo"] = "ao vivo ou ainda não disponível"
            continue
        if d["duracao"] < CFG["duracao_min_fonte_s"] or (d["h"] > d["w"] > 0):
            v["status"] = "pulado"; v["motivo"] = "curto ou vertical (não se recorta Short dos outros)"
            continue
        if d["duracao"] > CFG["duracao_max_fonte_s"]:
            v["status"] = "pulado"; v["motivo"] = "longo demais para transcrever"
            continue
        if baixar_audio(it["id"]):
            v.update(status="audio", duracao=d["duracao"], titulo=d["titulo"] or it["titulo"])
            prontos += 1; segundos += d["duracao"]
            log(f"[fontes] novo: {it['fonte']['nome']} | {it['titulo'][:70]} | {d['duracao']} s")
        else:
            v["status"] = "aguardando"
        gravar("vistos.json", vistos)
    gravar("vistos.json", vistos)
    log(f"[fontes] fim: {prontos} vídeos novos com áudio para transcrever")
