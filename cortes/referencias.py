"""Cortes que estão fazendo sucesso em OUTROS canais de cortes do nicho (pedido do Victor, 10/12).

Roda na nuvem (job preparar), só com a API do YouTube (canal autorizado) e o Gemini:
1. lista os envios recentes dos canais de referência (config.json "referencias") com views;
2. separa os que estão bombando (views por hora acima da mediana do próprio canal);
3. o Gemini assiste ao corte pelo link do YouTube, copia as primeiras e as últimas falas e aponta, numa lista com os vídeos
   recentes dos nossos canais de origem, de qual vídeo original o corte saiu;
4. grava em data/referencias.json. A etapa descobrir (PC) prioriza esses vídeos originais e a etapa escolher refaz o MESMO trecho.
"""
from __future__ import annotations
import re, statistics
from datetime import timedelta
import requests
from comum import CFG, agora, de_iso, iso, ler, gravar, log

API = "https://www.googleapis.com/youtube/v3"


def _dur(s: str) -> int:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def _envios(canal: str, h: dict, n: int = 20) -> list[dict]:
    j = requests.get(f"{API}/playlistItems", params={"part": "contentDetails", "playlistId": "UU" + canal[2:], "maxResults": n},
                     headers=h, timeout=30).json()
    ids = [i["contentDetails"]["videoId"] for i in j.get("items", [])]
    if not ids:
        return []
    vs = requests.get(f"{API}/videos", params={"part": "snippet,statistics,contentDetails,liveStreamingDetails", "id": ",".join(ids)},
                      headers=h, timeout=30).json().get("items", [])
    out = []
    for v in vs:
        if v.get("liveStreamingDetails") and not v["liveStreamingDetails"].get("actualEndTime"):
            continue
        out.append({"id": v["id"], "titulo": v["snippet"]["title"], "descricao": v["snippet"].get("description", "")[:1500],
                    "publicado": v["snippet"]["publishedAt"], "canal": v["snippet"]["channelTitle"], "canal_id": v["snippet"]["channelId"],
                    "views": int(v["statistics"].get("viewCount", 0)), "duracao": _dur(v["contentDetails"].get("duration", ""))})
    return out


PROMPT = """Você assiste a um CORTE publicado por um canal de cortes do YouTube e descobre de qual vídeo original ele saiu.
Ouça a fala do corte com atenção. Responda só JSON:
{"fala_inicio": "as 10 a 15 PRIMEIRAS palavras faladas no corte, exatamente como ditas (sem a vinheta/narração do canal de cortes, se houver)",
 "fala_fim": "as 10 a 15 ÚLTIMAS palavras faladas no corte, exatamente como ditas",
 "quem_fala": "nome de quem fala", "assunto": "assunto em até 8 palavras",
 "gancho": "a frase mais forte do corte, palavra por palavra (8 a 15 palavras)",
 "original": número do vídeo da LISTA de onde o corte saiu (pelo assunto, pelas pessoas, pelo cenário e pela data) ou -1 se nenhum,
 "certeza": 0 a 10}
LISTA (vídeos dos canais de origem publicados ANTES do corte):
"""


def atualizar() -> None:
    refs_canais = CFG.get("referencias") or []
    if not refs_canais:
        return
    import publicar
    from llm import ask_json
    if not publicar.pronto():
        log("[referencias] sem credenciais do YouTube; pulado"); return
    h = publicar._h()
    db = ler("referencias.json", {})
    # vídeos recentes das fontes (candidatos a original)
    origem = []
    for f in CFG["fontes"]:
        try:
            origem += [{**v, "fonte": f["nome"]} for v in _envios(f["id"], h, 25) if v["duracao"] >= CFG["duracao_min_fonte_s"]]
        except Exception as e:
            log(f"[referencias] envios de {f['nome']} falharam: {str(e)[:100]}")
    # cortes dos canais de referência, com nota de sucesso
    cand = []
    for rc in refs_canais:
        try:
            vs = [v for v in _envios(rc, h, 25) if agora() - de_iso(v["publicado"]) < timedelta(days=CFG.get("ref_dias", 12))]
        except Exception as e:
            log(f"[referencias] canal {rc} falhou: {str(e)[:100]}"); continue
        if not vs:
            continue
        vph = lambda v: v["views"] / max(3.0, (agora() - de_iso(v["publicado"])).total_seconds() / 3600)
        med = statistics.median(vph(v) for v in vs) or 0.1
        for v in vs:
            v["sucesso"] = round(vph(v) / med, 2)
            v["tipo"] = "short" if v["duracao"] <= 180 else "longo"
            if v["sucesso"] >= 1.0 and v["views"] >= CFG.get("ref_views_min", 1000) and v["id"] not in db:
                cand.append(v)
    cand.sort(key=lambda v: (-v["sucesso"] * (v["views"] ** 0.5)))
    novos = 0
    for v in cand:
        if novos >= CFG.get("ref_por_rodada", 14):
            break
        if v["tipo"] == "longo" and v["duracao"] > 2400:
            continue
        antes = [o for o in origem if de_iso(o["publicado"]) <= de_iso(v["publicado"]) + timedelta(minutes=10)
                 and agora() - de_iso(o["publicado"]) < timedelta(days=CFG["idade_max_h"] / 24 + 10)]
        if not antes:
            continue
        antes = sorted(antes, key=lambda o: o["publicado"], reverse=True)[:40]
        link = next((o for o in antes if o["id"] in v["descricao"]), None)
        lista = "\n".join(f"{i}. [{o['publicado'][:10]}] {o['fonte']}: {o['titulo']} ({o['duracao'] // 60} min)" for i, o in enumerate(antes))
        try:
            r = ask_json(PROMPT + lista, f"CORTE: \"{v['titulo']}\" do canal {v['canal']}, publicado {v['publicado'][:16]}, {v['duracao']} s.\n"
                         f"Descrição: {v['descricao'][:600]}", images=[f"https://www.youtube.com/watch?v={v['id']}"], temperature=0.1)
        except Exception as e:
            log(f"[referencias] Gemini não assistiu {v['id']}: {str(e)[:150]}")
            continue
        novos += 1
        if isinstance(r, list):
            r = next((x for x in r if isinstance(x, dict)), {})
        try:
            k = int(r.get("original", -1))
        except (TypeError, ValueError):
            k = -1
        orig = link or (antes[k] if 0 <= k < len(antes) and float(r.get("certeza", 0) or 0) >= 6 else None)
        db[v["id"]] = {"titulo": v["titulo"], "canal": v["canal"], "views": v["views"], "sucesso": v["sucesso"], "tipo": v["tipo"],
                       "duracao": v["duracao"], "publicado": v["publicado"], "visto_em": iso(agora()),
                       "original": orig["id"] if orig else None, "fonte": orig["fonte"] if orig else None,
                       "original_titulo": orig["titulo"] if orig else None, "original_publicado": orig["publicado"] if orig else None,
                       "fala_inicio": str(r.get("fala_inicio", ""))[:200], "fala_fim": str(r.get("fala_fim", ""))[:200],
                       "gancho": str(r.get("gancho", ""))[:200], "assunto": str(r.get("assunto", ""))[:100],
                       "status": "pendente" if orig else "sem_original"}
        log(f"[referencias] {v['canal']} | {v['titulo'][:60]} | {v['views']} views x{v['sucesso']} -> "
            + (f"original {orig['id']} ({orig['fonte']})" if orig else "original não achado"))
        gravar("referencias.json", db)
    # limpeza: 30 dias
    db = {k: x for k, x in db.items() if agora() - de_iso(x["visto_em"]) < timedelta(days=30)}
    gravar("referencias.json", db)
    log(f"[referencias] fim: {novos} cortes de sucesso analisados; {sum(1 for x in db.values() if x['status'] == 'pendente')} esperando ser refeitos")


def pendentes_por_video() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for k, x in ler("referencias.json", {}).items():
        if x.get("status") == "pendente" and x.get("original"):
            out.setdefault(x["original"], []).append({**x, "id": k})
    return out


def marcar(vid: str, status: str) -> None:
    db = ler("referencias.json", {})
    for x in db.values():
        if x.get("original") == vid and x.get("status") == "pendente":
            x["status"] = status
    gravar("referencias.json", db)
