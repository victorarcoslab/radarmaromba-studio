"""Posta no YouTube com data marcada (publishAt) e põe a capa. Só requests, sem SDK. Credenciais em cortes/.env
(vêm do segredo ENV_FILES): YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN, YOUTUBE_EXPECTED_CHANNEL_ID."""
from __future__ import annotations
import json, os, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from comum import CFG, HERE, BRT, vaga, agora, de_iso, iso, log, titulo_forte

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
API = "https://www.googleapis.com/youtube/v3"
_tok: dict = {}


def _env(k: str) -> str:
    v = os.environ.get(k, "").strip()
    f = HERE / ".env"
    if not v and f.exists():
        for line in f.read_text().splitlines():
            if line.startswith(k + "="):
                v = line.split("=", 1)[1].strip().strip('"')
    return v


def pronto() -> bool:
    return all(_env(k) for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN", "YOUTUBE_EXPECTED_CHANNEL_ID"))


def _h() -> dict:
    if _tok.get("exp", 0) < time.time() + 60:
        r = requests.post(TOKEN_URL, data={"client_id": _env("YOUTUBE_CLIENT_ID"), "client_secret": _env("YOUTUBE_CLIENT_SECRET"),
                                           "refresh_token": _env("YOUTUBE_REFRESH_TOKEN"), "grant_type": "refresh_token"}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"autorização do YouTube recusada ({r.status_code}): {r.text[:200]}")
        j = r.json(); _tok.update(v=j["access_token"], exp=time.time() + j.get("expires_in", 3600))
    return {"Authorization": f"Bearer {_tok['v']}"}


def trava_canal() -> None:
    """Este time só posta no canal de cortes: confere o id do canal autorizado antes de qualquer envio."""
    if _tok.get("canal_ok"):
        return
    r = requests.get(f"{API}/channels", params={"part": "id", "mine": "true"}, headers=_h(), timeout=30)
    r.raise_for_status()
    ids = [i["id"] for i in r.json().get("items", [])]
    if _env("YOUTUBE_EXPECTED_CHANNEL_ID") not in ids:
        raise RuntimeError(f"TRAVA: a autorização aponta para outro canal ({ids}); nada foi postado")
    _tok["canal_ok"] = True


class SemVaga(Exception):
    """A agenda do tipo já está cheia (limite por dia): o corte fica para outra rodada."""


def proximo_horario(tipo: str, postados: list[dict]) -> datetime:
    """Próximo horário livre do tipo (hora de Brasília), pelo menos 12 min à frente."""
    if CFG.get("por_dia"):                                       # Victor 15/12: limite por dia (1 Short + 1 longo)
        dt = vaga(tipo, postados)
        if dt is None:
            raise SemVaga(tipo)
        return dt
    # Victor 10/12: sem limite por dia. Sai o quanto antes, com um intervalo mínimo entre vídeos do mesmo tipo.
    gap = timedelta(minutes=CFG.get("intervalo_min", {}).get(tipo, 30))
    ult = max((de_iso(p["publica_em"]) for p in postados if p.get("tipo") == tipo), default=None)
    dt = agora() + timedelta(minutes=12)
    if ult and ult + gap > dt:
        dt = ult + gap
    return dt.replace(second=0, microsecond=0)


def sincronizar(postados: list[dict]) -> None:
    """Acerta os horários guardados com o que está de fato no YouTube (vídeo adiantado, publicado à mão ou apagado),
    para a agenda não reservar horário que já ficou livre."""
    futuros = [p for p in postados if p.get("youtube_id") and de_iso(p["publica_em"]) > agora() - timedelta(hours=1)]
    for i in range(0, len(futuros), 50):
        lote = futuros[i:i + 50]
        try:
            itens = requests.get("https://www.googleapis.com/youtube/v3/videos", params={"part": "status", "id": ",".join(p["youtube_id"] for p in lote)},
                                 headers=_h(), timeout=30).json().get("items", [])
        except Exception:
            return
        real = {v["id"]: v["status"] for v in itens}
        for p in lote:
            st = real.get(p["youtube_id"])
            if st is None or st.get("privacyStatus") == "public" or not st.get("publishAt"):
                p["publica_em"] = iso(agora() - timedelta(hours=2))          # já no ar (ou removido): o horário antigo fica livre
            else:
                p["publica_em"] = iso(de_iso(st["publishAt"].replace(".000Z", "Z").replace(".0Z", "Z")))


def descricao(c: dict) -> str:
    tags = " ".join("#" + "".join(ch for ch in t if ch.isalnum()) for t in c.get("tags", [])[:3])
    return (f"{c['descricao']}\n\n🎬 Vídeo original completo: {c['video_titulo']}\nhttps://www.youtube.com/watch?v={c['video']}"
            f"&t={int(c['inicio'])}s\nCanal de origem: {c['fonte']} ({c.get('fonte_arroba', '')})\n\n"
            f"{CFG['canal']['aviso']}\n\n{tags} {CFG['canal']['hashtags']}").strip()[:4900]


def enviar(video: Path, capa: Path | None, c: dict, quando: datetime) -> dict:
    trava_canal()
    titulo = titulo_forte(c["titulo"]) if c["tipo"] == "longo" else (titulo_forte(c["titulo"]) + " #shorts")
    body = {"snippet": {"title": titulo[:100], "description": descricao(c), "tags": c.get("tags", [])[:15] + CFG["canal"]["tags_fixas"] + [c["fonte"]],
                        "categoryId": CFG["canal"]["categoria"], "defaultLanguage": "pt-BR", "defaultAudioLanguage": "pt-BR"},
            "status": {"privacyStatus": "private", "publishAt": quando.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                       "selfDeclaredMadeForKids": False, "embeddable": True, "license": "youtube"}}
    size = video.stat().st_size
    r = requests.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                      headers={**_h(), "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
                               "X-Upload-Content-Length": str(size)}, data=json.dumps(body), timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"início do upload falhou: {r.status_code} {r.text[:300]}")
    sessao, offset, tent = r.headers["Location"], 0, 0
    vid = None
    with video.open("rb") as f:
        while vid is None:
            f.seek(offset); data = f.read(16 * 1024 * 1024)
            try:
                r = requests.put(sessao, headers={**_h(), "Content-Length": str(len(data)), "Content-Range": f"bytes {offset}-{offset + len(data) - 1}/{size}"},
                                 data=data, timeout=600)
            except requests.RequestException:
                r = None
            if r is not None and r.status_code in (200, 201):
                vid = r.json()["id"]
            elif r is not None and r.status_code == 308:
                rng = r.headers.get("Range"); offset = int(rng.split("-")[1]) + 1 if rng else 0; tent = 0
            else:
                tent += 1
                if tent > 5 or (r is not None and r.status_code < 500 and r.status_code != 429):
                    raise RuntimeError(f"upload falhou: {getattr(r, 'status_code', 'rede')} {getattr(r, 'text', '')[:300]}")
                time.sleep(2 ** tent)
                q = requests.put(sessao, headers={**_h(), "Content-Range": f"bytes */{size}", "Content-Length": "0"}, timeout=60)
                if q.status_code in (200, 201):
                    vid = q.json()["id"]
                elif q.status_code == 308 and q.headers.get("Range"):
                    offset = int(q.headers["Range"].split("-")[1]) + 1
    out = {"id": vid, "capa": False}
    if capa and capa.exists():
        t = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": vid, "uploadType": "media"},
                          headers={**_h(), "Content-Type": "image/jpeg"}, data=capa.read_bytes(), timeout=120)
        out["capa"] = t.status_code == 200
        if t.status_code != 200:
            out["capa_erro"] = f"{t.status_code} {t.text[:160]}"
    pl = CFG.get("playlists", {})
    lista = pl.get("Shorts") if c["tipo"] == "short" else pl.get(c["fonte"])
    if lista:       # playlist do criador (longos) ou dos Shorts; falha aqui não derruba a postagem
        try:
            p = requests.post("https://www.googleapis.com/youtube/v3/playlistItems", params={"part": "snippet"}, headers=_h(), timeout=60,
                              json={"snippet": {"playlistId": lista, "resourceId": {"kind": "youtube#video", "videoId": vid}}})
            out["playlist"] = p.status_code == 200
        except Exception:
            out["playlist"] = False
    return out


def retirar() -> None:
    """Tira da agenda (privado, sem data) os vídeos listados em config.json "retirar". Pode repetir: quem já saiu é pulado."""
    ids = [i for i in (CFG.get("retirar") or []) if i]
    if not ids or not pronto():
        return
    trava_canal()
    itens = requests.get(f"{API}/videos", params={"part": "status", "id": ",".join(ids)}, headers=_h(), timeout=30).json().get("items", [])
    for v in itens:
        st = v["status"]
        if st.get("privacyStatus") == "private" and not st.get("publishAt"):
            continue
        novo = {k: st[k] for k in ("embeddable", "license", "publicStatsViewable", "selfDeclaredMadeForKids") if k in st}
        novo["privacyStatus"] = "private"
        novo["publishAt"] = None                               # precisa ir nulo explícito: omitir o campo NÃO limpa a data
        r = requests.put(f"{API}/videos", params={"part": "status"}, headers={**_h(), "Content-Type": "application/json"},
                         json={"id": v["id"], "status": novo}, timeout=60)
        print(f"[retirar] {v['id']}: {'fora da agenda, privado' if r.status_code == 200 else 'falhou ' + str(r.status_code) + ' ' + r.text[:160]}", flush=True)
    time.sleep(3)
    for v in requests.get(f"{API}/videos", params={"part": "status", "id": ",".join(ids)}, headers=_h(), timeout=30).json().get("items", []):
        print(f"[retirar] conferido {v['id']}: {v['status'].get('privacyStatus')}, data {v['status'].get('publishAt') or 'nenhuma'}", flush=True)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["retirar"]:
        retirar()
