"""O Gemini lê a transcrição com tempos e escolhe os melhores momentos para Shorts e cortes longos,
já com título, gancho narrado, contexto e texto da capa. Nada pode ser inventado: tudo sai do que foi dito."""
from __future__ import annotations
import re
from comum import CFG, log
from llm import ask_json

SISTEMA = """Você é o editor-chefe de um canal brasileiro INDEPENDENTE de cortes do {tema} chamado "{canal}".
O canal recorta vídeos longos de {fontes} e transforma em vídeos próprios:
gancho narrado, título, contexto, legenda e capa. Público: {publico}.
Julio Balestrin aparece muito nos vídeos do Renato Cariani: quando o trecho é dele, o nome dele vai no título.

REGRAS QUE NÃO PODEM SER QUEBRADAS
1. Fidelidade total. Título, gancho, contexto e capa só podem afirmar o que a pessoa REALMENTE disse no trecho.
   Nunca invente fato, número, acusação, crime, briga ou reação. Nunca ponha palavras na boca de ninguém.
2. Opinião é opinião: atribua ("Cariani diz que...", "Para o Toguro..."). Acusações contra terceiros nunca viram fato no
   título ou na capa; use a fala atribuída ou a pergunta que o trecho levanta.
3. Sem palavrão, xingamento, insulto a grupos, violência gráfica ou conteúdo sexual em título, capa e gancho
   (isso derruba os anúncios). Se o trecho depende disso, não escolha o trecho.
4. Não escolha trechos de propaganda de suplemento, curso, consultoria, cupom, aposta ou qualquer produto, pedido de
   doação, leitura de superchat,
   vinheta, ou em que a pessoa só lê notícia de outro veículo sem comentar.
5. CORTE PRECISO (regra mais importante do canal). Antes de escolher, monte o "mapa" com TODOS os assuntos do vídeo e
   onde cada um começa e termina. Cada momento começa na PRIMEIRA frase em que a pessoa entra no assunto (não no meio de
   um raciocínio, não numa resposta sem a pergunta, não com "e", "mas", "então", "por isso" pendurados no que veio antes)
   e termina na ÚLTIMA frase que fecha a ideia (conclusão, frase de efeito ou resposta completa), antes de a pessoa
   mudar de assunto. Nunca termine em frase pela metade nem em gancho para o assunto seguinte.
6. Use só tempos que existem na transcrição. inicio e fim em segundos.
7. Nada de assuntos repetidos entre os momentos do mesmo vídeo.
8. SAÚDE (regra do YouTube para conteúdo médico e de drogas). NUNCA escolha trecho que ensina, recomenda ou incentiva o
   uso de anabolizantes, hormônios, SARMs, GH, insulina, diuréticos, remédios para emagrecer, estimulantes ou qualquer
   substância controlada: nada de dose, ciclo, marca, onde comprar, "vale a pena", "todo mundo usa". Também não escolha
   promessa de cura, dieta extrema, jejum prolongado, desidratação para "secar", nem conselho de largar tratamento
   médico. Trecho que só RELATA ou ALERTA sobre riscos e efeitos colaterais pode entrar, desde que título, gancho e
   capa tratem como alerta, sem glamour. Prefira: treino, técnica de exercício, rotina, dieta comum, disciplina,
   mentalidade, bastidores, histórias, competições, opiniões e resenha entre eles.
9. Título e capa não prometem resultado ("perca 10 kg", "cresça em 30 dias") nem dão diagnóstico. Sem humilhar o corpo
   de ninguém.

O QUE ENTREGAR (JSON)
{{"mapa": [{{"assunto": "...", "inicio": 0, "fim": 0}}, ...], "shorts": [MOMENTO...], "longos": [MOMENTO...]}}
- shorts: até {n_short} momentos de {smin} a {smax} segundos, os mais fortes (frase de impacto, virada, dado surpreendente).
- longos: até {n_longo} momento de {lmin} a {lmax} segundos (um bloco inteiro sobre um assunto só). Se o vídeo não tiver um
  bloco assim, devolva lista vazia.
MOMENTO = {{
 "inicio": 123.4, "fim": 178.9,
 "primeira_frase": "as 6 a 8 primeiras palavras do momento, copiadas EXATAMENTE da transcrição",
 "ultima_frase": "as 6 a 8 últimas palavras do momento, copiadas EXATAMENTE da transcrição",
 "abre_como": "como o momento abre o assunto (1 frase)", "fecha_como": "como o momento fecha a ideia (1 frase)",
 "nota": 1-10 (força do momento para quem nunca viu o vídeo),
 "titulo": "título do YouTube, até 70 caracteres, específico, com o nome de quem fala; sem CAIXA ALTA inteira",
 "gancho": "1 ou 2 frases (até 30 palavras no Short, até 45 no longo) que o NOSSO narrador fala antes do corte, dando o contexto que falta e a pergunta que o trecho responde. Sem repetir a fala.",
 "contexto": "legenda fixa curta no topo do vídeo, até 6 palavras",
 "capa_linhas": [[{{"t": "PALAVRAS", "cor": "branco|amarelo|vermelho"}}, ...], ...]  (1 ou 2 linhas ENORMES, no máximo 5 palavras no total, 2 cores por linha no máximo; a palavra mais forte em amarelo ou vermelho),
 "capa_legenda": "frase curta de até 5 palavras dita no trecho, para o balão pequeno do topo (cópia fiel)",
 "capa_tempo": segundo do trecho em que quem fala está com a expressão mais forte,
 "descricao": "2 a 3 frases neutras resumindo o que é dito",
 "tags": ["8 a 12 tags"],
 "assunto": "assunto em 3 palavras"
}}"""


def transcricao(palavras: list[dict], bloco: float = 10.0) -> str:
    linhas, ini, buf = [], None, []
    for p in palavras:
        if ini is None:
            ini = p["t"]
        buf.append(p["w"])
        if p["t"] - ini >= bloco:
            linhas.append(f"[{ini:.0f}] " + " ".join(buf)); ini, buf = None, []
    if buf:
        linhas.append(f"[{ini:.0f}] " + " ".join(buf))
    return "\n".join(linhas)


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9à-ú]", "", w.lower())


def ancora(palavras: list[dict], frase: str, t: float, fim: bool, janela: float = 25.0) -> int | None:
    """Índice da palavra em que a frase citada começa (ou termina, se fim=True), procurando perto do tempo t."""
    alvo = [x for x in (_norm(w) for w in str(frase).split()) if x]
    if len(alvo) < 3:
        return None
    toks = [_norm(p["w"]) for p in palavras]
    melhor, onde = 0.0, None
    for i in range(len(palavras) - len(alvo) + 1):
        ref = palavras[i + (len(alvo) - 1 if fim else 0)]["t"]
        if abs(ref - t) > janela:
            continue
        iguais = sum(1 for k, a in enumerate(alvo) if toks[i + k] == a) / len(alvo)
        nota = iguais - abs(ref - t) / (janela * 20)
        if iguais >= 0.7 and nota > melhor:
            melhor, onde = nota, i + (len(alvo) - 1 if fim else 0)
    return onde


def _ajusta(m: dict, palavras: list[dict], lim: dict, dur: float) -> dict | None:
    """Confere o momento e prende início/fim nas palavras exatas citadas pelo Gemini (ou, sem citação, numa pausa)."""
    try:
        a, b = float(m["inicio"]), float(m["fim"])
    except (KeyError, TypeError, ValueError):
        return None
    ts = [p["t"] for p in palavras]
    if not ts or a < 0 or b > dur + 5 or b <= a:
        return None

    def pausa_perto(t, antes):
        melhor, alvo = 0.0, t
        for i in range(1, len(ts)):
            if abs(ts[i] - t) <= 2.5 and ts[i] - ts[i - 1] > melhor:
                melhor, alvo = ts[i] - ts[i - 1], (ts[i] - 0.25 if antes else ts[i - 1] + 0.9)
        return alvo
    i0 = ancora(palavras, m.get("primeira_frase", ""), a, False)
    i1 = ancora(palavras, m.get("ultima_frase", ""), b, True)
    preciso = i0 is not None and i1 is not None and i1 > i0
    if preciso:
        a = max(0.0, ts[i0] - 0.2)
        prox = ts[i1 + 1] if i1 + 1 < len(ts) else dur
        fim_pal = palavras[i1].get("f") or ts[i1] + 0.6
        b = min(dur, max(fim_pal + 0.12, min(prox - 0.05, fim_pal + 0.45)))
    else:
        a, b = max(0.0, pausa_perto(a, True)), min(dur, pausa_perto(b, False))
    d = b - a
    if d < lim["min_s"] * 0.85 or d > lim["max_s"] * 1.1:
        return None
    linhas = m.get("capa_linhas") or []
    ok = []
    for l in linhas[:2]:
        segs = [{"t": str(s.get("t", "")).strip().upper(), "cor": s.get("cor", "branco")} for s in l if str(s.get("t", "")).strip()]
        if segs:
            ok.append(segs)
    if not ok or not str(m.get("titulo", "")).strip() or not str(m.get("gancho", "")).strip():
        return None
    try:
        ct = float(m.get("capa_tempo", a + d / 2))
    except (TypeError, ValueError):
        ct = a + d / 2
    return {"inicio": round(a, 2), "fim": round(b, 2), "nota": float(m.get("nota", 5) or 5), "titulo": str(m["titulo"]).strip()[:95],
            "gancho": str(m["gancho"]).strip(), "contexto": str(m.get("contexto", "")).strip()[:48], "capa_linhas": ok,
            "capa_legenda": str(m.get("capa_legenda", "")).strip()[:40], "capa_tempo": round(min(max(ct, a), b) - a, 2),
            "descricao": str(m.get("descricao", "")).strip(), "tags": [str(t)[:30] for t in (m.get("tags") or [])][:12],
            "assunto": str(m.get("assunto", "")).strip(), "preciso": preciso,
            "abre_como": str(m.get("abre_como", "")).strip(), "fecha_como": str(m.get("fecha_como", "")).strip()}


def escolher(video: dict, assuntos_recentes: list[str]) -> list[dict]:
    """Devolve os momentos escolhidos (tipo short/longo) de um vídeo novo."""
    s, l = CFG["short"], CFG["longo"]
    sistema = SISTEMA.format(canal=CFG["canal"]["nome"], tema=CFG["canal"]["tema"], publico=CFG["canal"]["publico"], fontes=", ".join(f["nome"] for f in CFG["fontes"]),
                             n_short=CFG["por_video"]["short"] + 1, n_longo=CFG["por_video"]["longo"],
                             smin=s["min_s"] + 4, smax=s["max_s"] - 6, lmin=l["min_s"] + 20, lmax=l["max_s"] - 30)
    user = (f"VÍDEO: {video['titulo']}\nCANAL: {video['fonte']['nome']}\nDURAÇÃO: {video['duracao']} s\n"
            f"ASSUNTOS QUE O NOSSO CANAL JÁ POSTOU NOS ÚLTIMOS DIAS (não repetir): {'; '.join(assuntos_recentes[-40:]) or 'nenhum'}\n\n"
            "TRANSCRIÇÃO AUTOMÁTICA (o número entre colchetes é o segundo em que a linha começa; pode ter erros de nome):\n"
            + transcricao(video["palavras"]))
    d = ask_json(sistema, user, temperature=0.6)
    out = []
    for tipo, chave, lim in (("short", "shorts", s), ("longo", "longos", l)):
        bons = [x for x in (_ajusta(m, video["palavras"], lim, video["duracao"]) for m in (d.get(chave) or []) if isinstance(m, dict)) if x]
        bons.sort(key=lambda x: (-int(x["preciso"]), -x["nota"]))
        usados = []
        for m in bons:
            if m["nota"] < CFG["nota_minima"] or any(m["inicio"] < u["fim"] and u["inicio"] < m["fim"] for u in usados):
                continue
            usados.append(m)
            if len(usados) >= CFG["por_video"][tipo]:
                break
        for i, m in enumerate(usados):
            pal = [{"t": round(p["t"] - m["inicio"], 2), "w": p["w"]} for p in video["palavras"] if m["inicio"] - 0.05 <= p["t"] <= m["fim"]]
            antes = " ".join(p["w"] for p in video["palavras"] if m["inicio"] - 25 <= p["t"] < m["inicio"] - 0.05)
            depois = " ".join(p["w"] for p in video["palavras"] if m["fim"] < p["t"] <= m["fim"] + 25)
            out.append({**m, "tipo": tipo, "clip": f"{video['id']}_{tipo[0]}{i + 1}", "video": video["id"], "video_titulo": video["titulo"],
                        "fonte": video["fonte"]["nome"], "fonte_arroba": video["fonte"].get("arroba", ""), "palavras": pal, "antes": antes, "depois": depois,
                        "publicado": video["publicado"], "status": "novo"})
    log(f"[escolher] {video['id']}: {sum(1 for o in out if o['tipo'] == 'short')} shorts, {sum(1 for o in out if o['tipo'] == 'longo')} longos")
    return out
