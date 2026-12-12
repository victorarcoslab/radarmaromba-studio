"""O Gemini lê a transcrição com tempos e escolhe os melhores momentos para Shorts e cortes longos,
já com título, gancho narrado, contexto e texto da capa. Nada pode ser inventado: tudo sai do que foi dito."""
from __future__ import annotations
import re
from comum import CFG, log, titulo_forte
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
8. CONTEÚDO DE TERCEIROS. Se o vídeo é a gravação de um programa de emissora de TV/rádio, portal ou podcast que NÃO pertence
   a quem fala (ex.: entrevista na Jovem Pan, CNN, Band, Globo, Record, SBT, Flow, Podpah ou podcast de outro canal), preencha "terceiros" com o nome do veículo e devolva shorts e longos vazios: o canal só corta material próprio deles.
9. SAÚDE (regra do YouTube para conteúdo médico e de drogas). NUNCA escolha trecho que ensina, recomenda ou incentiva o
   uso de anabolizantes, hormônios, SARMs, GH, insulina, diuréticos, remédios para emagrecer, estimulantes ou qualquer
   substância controlada: nada de dose, ciclo, marca, onde comprar, "vale a pena", "todo mundo usa". Também não escolha
   promessa de cura, dieta extrema, jejum prolongado, desidratação para "secar", nem conselho de largar tratamento
   médico. Trecho que só RELATA ou ALERTA sobre riscos e efeitos colaterais pode entrar, desde que título, gancho e
   capa tratem como alerta, sem glamour. Prefira: treino, técnica de exercício, rotina, dieta comum, disciplina,
   mentalidade, bastidores, histórias, competições, opiniões e resenha entre eles.
10. Título e capa não prometem resultado ("perca 10 kg", "cresça em 30 dias") nem dão diagnóstico. Sem humilhar o corpo
   de ninguém.
11. FORA DO TEMA. O canal é só de {tema}. Se o vídeo inteiro trata de outra coisa (futebol, carros, política, games,
   fofoca sem relação com treino, vlog de viagem ou de compras), devolva shorts e longos vazios. Num vídeo misto, escolha
   só os trechos do tema.

O QUE ENTREGAR (JSON)
{{"terceiros": "" (ou o nome do veículo), "mapa": [{{"assunto": "...", "inicio": 0, "fim": 0}}, ...], "shorts": [MOMENTO...], "longos": [MOMENTO...]}}
- shorts: até {n_short} momentos de {smin} a {smax} segundos, os mais fortes (frase de impacto, virada, dado surpreendente).
- longos: até {n_longo} momentos de {lmin} a {lmax} segundos (um bloco inteiro sobre um assunto só, do começo ao fim da explicação).
  Os longos são o principal do canal: use o "mapa" e, em todo vídeo com mais de 8 minutos, entregue pelo menos 1 longo com o
  assunto mais forte. Só devolva lista vazia se nenhum assunto do tema durar {lmin} segundos.
MOMENTO = {{
 "inicio": 123.4, "fim": 178.9,
 "primeira_frase": "as 6 a 8 primeiras palavras do momento, copiadas EXATAMENTE da transcrição",
 "ultima_frase": "as 6 a 8 últimas palavras do momento, copiadas EXATAMENTE da transcrição",
 "abre_como": "como o momento abre o assunto (1 frase)", "fecha_como": "como o momento fecha a ideia (1 frase)",
 "nota": 1-10 (força do momento para quem nunca viu o vídeo),
 "titulo": "título do YouTube TODO EM CAIXA ALTA, CURTO (até 45 caracteres, 3 a 7 palavras), SENSACIONALISTA e chamativo: a frase mais chocante do trecho, a revelação, o conflito ou a pergunta que dá vontade de clicar, com o nome de quem fala quando couber (ex.: \"RENAN DETONA A SECRETÁRIA AO VIVO\", \"ELE NÃO ACREDITOU NO QUE OUVIU\"). Forte no tom, mas fiel ao que foi dito",
 "gancho": "1 ou 2 frases (até 30 palavras no Short, até 45 no longo) que o NOSSO narrador fala antes do corte, dando o contexto que falta e a pergunta que o trecho responde. Sem repetir a fala.",
 "contexto": "legenda fixa curta no topo do vídeo, até 6 palavras",
 "capa_linhas": [[{{"t": "PALAVRAS", "cor": "branco|amarelo|vermelho"}}, ...], ...]  (1 ou 2 linhas ENORMES, no máximo 5 palavras no total, 2 cores por linha no máximo; a palavra mais forte em amarelo ou vermelho),
 "capa_legenda": "frase curta e COMPLETA de 2 a 5 palavras dita no trecho, que faça sentido sozinha (nunca cortada no meio), para o balão pequeno do topo",
 "gancho_frase": "SÓ NOS SHORTS: a frase mais forte e chocante do momento (6 a 14 palavras, 2 a 4 segundos), copiada EXATAMENTE da transcrição; ela abre o Short antes do começo do assunto, então tem que prender sozinha nos 3 primeiros segundos",
 "referencia": "id do CORTE DE SUCESSO que este momento refaz (da lista abaixo), ou vazio",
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
    return {"inicio": round(a, 2), "fim": round(b, 2), "nota": float(m.get("nota", 5) or 5), "titulo": titulo_forte(str(m["titulo"])),
            "gancho": str(m["gancho"]).strip(), "contexto": str(m.get("contexto", "")).strip()[:48], "capa_linhas": ok,
            "capa_legenda": " ".join(str(m.get("capa_legenda", "")).split()[:6])[:44], "capa_tempo": round(min(max(ct, a), b) - a, 2),
            "descricao": str(m.get("descricao", "")).strip(), "tags": [str(t)[:30] for t in (m.get("tags") or [])][:12],
            "assunto": str(m.get("assunto", "")).strip(), "preciso": preciso,
            "abre_como": str(m.get("abre_como", "")).strip(), "fecha_como": str(m.get("fecha_como", "")).strip(),
            "gancho_frase": str(m.get("gancho_frase", "")).strip()[:160], "referencia": str(m.get("referencia", "") or "").strip()[:20]}


AFINAR = """Você é o editor que marca o ponto EXATO de corte de um vídeo de musculação e fitness. Recebe duas janelas da transcrição com as
palavras numeradas (número:palavra): uma em volta do INÍCIO atual do corte e outra em volta do FIM atual.
Escolha:
- "inicio": o número da PRIMEIRA palavra do corte. Tem que ser a primeira palavra de uma frase em que a pessoa ENTRA no assunto,
  entendível por quem não ouviu nada antes. Nunca no meio de frase; nunca numa resposta sem a pergunta; nunca começando com
  "e", "mas", "então", "aí", "por isso", "porque", "agora" pendurados no que veio antes; nunca com pronome sem referente
  ("ele", "isso", "essas pessoas") cujo sentido está no que veio antes.
- "fim": o número da ÚLTIMA palavra do corte. Tem que ser a última palavra de uma frase que FECHA a ideia (conclusão, frase de
  efeito, resposta completa). Nunca em frase pela metade, nunca em "então,", "mas", "e" soltos, nunca no começo do assunto seguinte.
  Se o raciocínio continua depois do fim atual, avance até a frase em que ele realmente se fecha.
Mude o mínimo necessário: se o ponto atual já está certo, repita o número atual. Se dentro das janelas não existe um começo
limpo ou um fim limpo, responda ok=false.
JSON: {"inicio": n, "fim": n, "ok": true|false, "motivo": "curto"}"""


def _tempos(palavras: list[dict], i0: int, i1: int, dur: float) -> tuple[float, float]:
    ts = [p["t"] for p in palavras]
    a = max(0.0, ts[i0] - 0.2)
    prox = ts[i1 + 1] if i1 + 1 < len(ts) else dur
    fim_pal = palavras[i1].get("f") or ts[i1] + 0.6
    return round(a, 2), round(min(dur, max(fim_pal + 0.12, min(prox - 0.05, fim_pal + 0.45))), 2)


def afinar(m: dict, palavras: list[dict], lim: dict, dur: float, dica: str = "") -> dict | None:
    """Segunda passada só nas bordas: o Gemini vê as palavras numeradas em volta do início e do fim e crava a palavra exata.
    Devolve o momento ajustado, ou None se não existe corte limpo (ou se o tamanho sai do limite)."""
    ts = [p["t"] for p in palavras]
    i0 = next((i for i, t in enumerate(ts) if t >= m["inicio"]), None)
    i1 = max((i for i, t in enumerate(ts) if t <= m["fim"]), default=None)
    if i0 is None or i1 is None or i1 <= i0:
        return None
    ja, jb = max(0, i0 - 90), min(len(ts) - 1, i0 + 60)
    ka, kb = max(0, i1 - 60), min(len(ts) - 1, i1 + 150)
    num = lambda x, y: " ".join(f"{i}:{palavras[i]['w']}" for i in range(x, y + 1))
    user = (f"ASSUNTO DO CORTE: {m.get('assunto', '')}. {m.get('abre_como', '')} {m.get('fecha_como', '')}\n"
            f"INÍCIO ATUAL: palavra {i0}. FIM ATUAL: palavra {i1}. Tamanho permitido do corte: {lim['min_s']} a {lim['max_s']} segundos "
            f"(hoje tem {m['fim'] - m['inicio']:.0f} s; cada 10 palavras valem uns 4 s).\n\n"
            f"JANELA DO INÍCIO:\n{num(ja, jb)}\n\nJANELA DO FIM:\n{num(ka, kb)}"
            + (f"\n\nO REVISOR REPROVOU O CORTE ATUAL POR ISTO (corrija exatamente esse ponto): {dica}" if dica else ""))
    try:
        r = ask_json(AFINAR, user, temperature=0.1)
        if r.get("ok") is False:
            log(f"[afinar] sem corte limpo: {str(r.get('motivo', ''))[:120]}")
            return None
        n0, n1 = int(r["inicio"]), int(r["fim"])
    except Exception as e:
        log(f"[afinar] indisponível ({str(e)[:100]}); mantém o corte")
        return m
    if not (ja <= n0 <= jb and ka <= n1 <= kb and n1 > n0):
        return None
    a, b = _tempos(palavras, n0, n1, dur)
    if b - a < lim["min_s"] * 0.85 or b - a > lim["max_s"] * 1.1:
        log(f"[afinar] corte limpo ficaria com {b - a:.0f} s, fora do limite")
        return None
    abs_capa = m["inicio"] + m.get("capa_tempo", 0)
    return {**m, "inicio": a, "fim": b, "capa_tempo": round(min(max(abs_capa, a), b) - a, 2), "preciso": True, "afinado": [n0 - i0, n1 - i1]}


def escolher(video: dict, assuntos_recentes: list[str]) -> list[dict]:
    """Devolve os momentos escolhidos (tipo short/longo) de um vídeo novo."""
    s, l = CFG["short"], CFG["longo"]
    refs = video.get("referencias") or []
    nr = {"short": sum(1 for r in refs if r["tipo"] == "short"), "longo": sum(1 for r in refs if r["tipo"] == "longo")}
    sistema = SISTEMA.format(canal=CFG["canal"]["nome"], tema=CFG["canal"]["tema"], publico=CFG["canal"]["publico"], fontes=", ".join(f["nome"] for f in CFG["fontes"]),
                             n_short=CFG["por_video"]["short"] + 2 + nr["short"], n_longo=CFG["por_video"]["longo"] + 1 + nr["longo"],
                             smin=s["min_s"] + 4, smax=s["max_s"] - 6, lmin=l["min_s"] + 20, lmax=l["max_s"] - 30)
    user = (f"VÍDEO: {video['titulo']}\nCANAL: {video['fonte']['nome']}\nDURAÇÃO: {video['duracao']} s\n"
            f"ASSUNTOS QUE O NOSSO CANAL JÁ POSTOU NOS ÚLTIMOS DIAS (não repetir): {'; '.join(assuntos_recentes[-40:]) or 'nenhum'}\n\n"
            + (("\nCORTES DE SUCESSO: outros canais de cortes já cortaram estes trechos DESTE vídeo e eles estão bombando. PRIORIDADE MÁXIMA: "
                "refaça CADA UM deles, com o mesmo começo e o mesmo fim (ache as falas abaixo na transcrição; se o canal de cortes "
                "recortou mal, acerte as bordas para o assunto ficar completo), no mesmo tipo (short/longo), e ponha o id em \"referencia\". "
                "Depois, se sobrar, escolha outros momentos como sempre.\n"
                + "\n".join(f"- id {r['id']} | {r['tipo']} de {r['duracao']} s | {r['views']} views | título: {r['titulo']} | assunto: {r.get('assunto', '')} | "
                             f"começa: \"{r.get('fala_inicio', '')}\" | termina: \"{r.get('fala_fim', '')}\"" for r in refs) + "\n\n") if refs else "")
            + "TRANSCRIÇÃO AUTOMÁTICA (o número entre colchetes é o segundo em que a linha começa; pode ter erros de nome):\n"
            + transcricao(video["palavras"]))
    d = ask_json(sistema, user, temperature=0.6)
    if isinstance(d, list):                                 # às vezes o Gemini devolve a lista direto
        d = next((x for x in d if isinstance(x, dict) and ("shorts" in x or "longos" in x)), {"shorts": [x for x in d if isinstance(x, dict)]})
    if str(d.get("terceiros") or "").strip():
        log(f"[escolher] {video['id']}: pulado, programa de terceiros ({str(d['terceiros'])[:60]})")
        return []
    import revisar
    out = []
    for tipo, chave, lim in (("short", "shorts", s), ("longo", "longos", l), ("longo", "longos2", l)):
        if chave == "longos2":                                # nenhum longo passou: pede de novo, só longos, em outros blocos
            if any(o["tipo"] == "longo" for o in out) or video["duracao"] < 480:
                break
            try:
                d2 = ask_json(sistema, user + "\n\nATENÇÃO: nesta resposta devolva \"shorts\": [] e SOMENTE \"longos\": 3 blocos DIFERENTES entre si, "
                              f"cada um de {l['min_s'] + 20} a {l['max_s'] - 30} segundos, cada um com um assunto completo do tema do canal. Comece cada bloco na frase "
                              "que abre o assunto (uma pergunta ou a apresentação do tema) e termine numa frase de conclusão, com ponto final, "
                              "nunca numa palavra solta. Prefira blocos que fecham bem a ideia aos mais chamativos.", temperature=0.4)
                if isinstance(d2, list):
                    d2 = next((x for x in d2 if isinstance(x, dict) and "longos" in x), {})
                d = {"longos2": d2.get("longos") or []}
                log(f"[escolher] {video['id']}: 2o pedido de longos trouxe {len(d['longos2'])}")
            except Exception as e:
                log(f"[escolher] {video['id']}: 2o pedido de longos falhou ({str(e)[:100]})")
                break
        bons = [x for x in (_ajusta(m, video["palavras"], lim, video["duracao"]) for m in (d.get(chave) or []) if isinstance(m, dict)) if x]
        log(f"[escolher] {video['id']}: {chave} propostos {len(d.get(chave) or [])}, no tamanho {len(bons)}")
        ids_ref = {r["id"] for r in refs}
        for m in bons:
            if m["referencia"] not in ids_ref:
                m["referencia"] = ""
        bons.sort(key=lambda x: (-int(bool(x["referencia"])), -int(x["preciso"]), -x["nota"]))
        usados = []
        for m in bons:
            if len(usados) >= CFG["por_video"][tipo] + nr[tipo] and not m["referencia"]:
                break
            if m["nota"] < CFG["nota_minima"] and not m["referencia"]:
                continue
            m = afinar(m, video["palavras"], lim, video["duracao"])         # crava a palavra exata do começo e do fim
            if not m or any(m["inicio"] < u["fim"] and u["inicio"] < m["fim"] for u in usados + out):
                continue
            pal = [{"t": round(p["t"] - m["inicio"], 2), "w": p["w"]} for p in video["palavras"] if m["inicio"] - 0.05 <= p["t"] <= m["fim"]]
            antes = " ".join(p["w"] for p in video["palavras"] if m["inicio"] - 25 <= p["t"] < m["inicio"] - 0.05)
            depois = " ".join(p["w"] for p in video["palavras"] if m["fim"] < p["t"] <= m["fim"] + 25)
            c = {**m, "tipo": tipo, "clip": f"{video['id']}_{tipo[0]}{len(usados) + 1}", "video": video["id"], "video_titulo": video["titulo"],
                 "fonte": video["fonte"]["nome"], "fonte_arroba": video["fonte"].get("arroba", ""), "palavras": pal, "antes": antes, "depois": depois,
                 "publicado": video["publicado"], "status": "novo"}
            ok, motivo = revisar.revisar(c)                                   # o revisor barra ANTES de gastar download no PC
            for _ in range(3 if tipo == "longo" else 1):                      # refaz as bordas com o que o revisor apontou (longo: até 3 vezes)
                if ok or not motivo.startswith("corte impreciso"):
                    break
                m2 = afinar(m, video["palavras"], lim, video["duracao"], dica=motivo[17:300])
                if m2 and (m2["inicio"], m2["fim"]) != (m["inicio"], m["fim"]) and not any(m2["inicio"] < u["fim"] and u["inicio"] < m2["fim"] for u in usados + out):
                    m = m2
                    c.update(m, palavras=[{"t": round(p["t"] - m["inicio"], 2), "w": p["w"]} for p in video["palavras"] if m["inicio"] - 0.05 <= p["t"] <= m["fim"]],
                             antes=" ".join(p["w"] for p in video["palavras"] if m["inicio"] - 25 <= p["t"] < m["inicio"] - 0.05),
                             depois=" ".join(p["w"] for p in video["palavras"] if m["fim"] < p["t"] <= m["fim"] + 25))
                    ok, motivo = revisar.revisar(c)
                else:
                    break
            if not ok:
                continue
            c["revisado"] = True
            if video.get("audio"):                                            # legenda: modelo grande + conferência ouvindo o áudio
                try:
                    import legendas
                    pf = legendas.conferir_com_audio(legendas.fino(video["audio"], c["inicio"], c["fim"]), video["audio"])
                    if len(pf) >= 0.6 * len(c["palavras"]):
                        c["palavras"] = [{"t": round(max(0.0, p["t"] - c["inicio"]), 2), "f": round(max(0.0, p.get("f", p["t"] + 0.4) - c["inicio"]), 2), "w": p["w"]} for p in pf]
                        c["legenda"] = "conferida"
                except Exception as e:
                    log(f"[legendas] {c['clip']}: ficou a transcrição simples ({str(e)[:120]})")
            usados.append(c)
        out.extend(usados)
    log(f"[escolher] {video['id']}: {sum(1 for o in out if o['tipo'] == 'short')} shorts, {sum(1 for o in out if o['tipo'] == 'longo')} longos")
    return out
