"""Revisor (portão antes de postar): o Gemini confere título, gancho, capa e descrição contra o que foi dito no trecho.
Reprova o que inventa, distorce, acusa sem atribuir ou usa linguagem que derruba anúncios. Tenta consertar 1 vez."""
from __future__ import annotations
import re
from comum import log, titulo_forte
from llm import ask_json

PROIBIDAS = re.compile(r"\b(porra|caralh\w*|merda|put[ao]s?|fdp|foda\w*|vagabund\w+|bost\w+|desgraçad\w+|viad\w+|estupr\w+|suic[ií]d\w+)\b", re.I)

SUBSTANCIAS = re.compile(r"\b(anabolizant\w+|esteroid\w+|ester[oó]id\w+|bomba(s|do|da)?|ciclo(s)?|testosterona|durateston|deca|trembolona|oxandrolona|stanozolol|dianabol|hemogenin|boldenona|primobolan|masteron|clembuterol|sarms?|gh|insulina|ozempic|mounjaro|sibutramina|diur[eé]tic\w+)\b", re.I)

SISTEMA = """Você é o revisor final de um canal independente de cortes do mundo maromba (musculação e fitness). Recebe a TRANSCRIÇÃO de um trecho (fala real,
transcrição automática) e os TEXTOS que o canal escreveu para publicar o corte. Seu trabalho é proteger o canal
de erro factual, difamação, perda de anúncios e violação das regras do YouTube sobre saúde e drogas.

Reprove (aprovado=false) se algum texto:
- afirma algo que não foi dito no trecho, exagera, inverte o sentido ou promete o que o vídeo não entrega;
  (O título TODO EM CAIXA ALTA, curto e sensacionalista é o estilo do canal: NÃO reprove pelo tom forte, só se o
  título afirmar algo falso. Se corrigir o título, mantenha em CAIXA ALTA e com até 45 caracteres.)
- apresenta como FATO uma acusação ou ofensa contra pessoa/grupo (precisa estar atribuída a quem fala, ou em forma de pergunta);
- tem palavrão, insulto, violência gráfica, conteúdo sexual ou pedido de voto/doação;
- erra o nome de quem fala;
- promete resultado físico, cura ou dá diagnóstico; humilha o corpo de alguém.
SAÚDE (motivo de reprovação sem conserto, saude_ok=false): o TRECHO ensina, recomenda, normaliza ou incentiva o uso de
anabolizantes, esteroides, hormônios (testosterona, GH, insulina), SARMs, diuréticos, remédios para emagrecer, estimulantes
ou outra substância controlada (dose, ciclo, marca, como conseguir, "vale a pena", relato que glamouriza); recomenda dieta
extrema, jejum prolongado, desidratação ou largar tratamento médico; faz afirmação médica perigosa; ou é propaganda de
suplemento, curso, aposta ou produto. Trecho que só alerta sobre riscos ou conta uma história sem incentivar pode passar
(saude_ok=true), desde que os textos do canal tratem como alerta.
CORTE PRECISO: você também recebe o que foi dito logo ANTES e logo DEPOIS do trecho. Reprove (corte_ok=false) se o trecho
começa no meio de um raciocínio (depende do que veio antes para se entender, abre com resposta sem a pergunta, ou com
"e/mas/então/por isso" pendurado), se termina com frase ou ideia pela metade, ou se o assunto claramente continua no
DEPOIS e o trecho parou antes da conclusão. Se o trecho abre o assunto e fecha a ideia, corte_ok=true.
Se der para consertar trocando poucas palavras, devolva os campos corrigidos em "correcoes" (mesmas chaves: titulo, gancho,
contexto, capa_legenda, descricao, capa_linhas) e aprovado=true. Se o problema é o próprio trecho, aprovado=false.
Responda JSON: {"aprovado": true|false, "corte_ok": true|false, "saude_ok": true|false, "confianca": 0-1, "motivo": "curto", "correcoes": {}}"""


def revisar(c: dict) -> tuple[bool, str]:
    fala = " ".join(p["w"] for p in c.get("palavras", []))
    capa = " / ".join(" ".join(s["t"] for s in l) for l in c["capa_linhas"])
    user = (f"QUEM FALA / CANAL DE ORIGEM: {c['fonte']}\nVÍDEO ORIGINAL: {c['video_titulo']}\n\nTRANSCRIÇÃO DO TRECHO:\n{fala}\n\n"
            f"O QUE FOI DITO LOGO ANTES (fora do corte): ...{c.get('antes', '')}\n\nO QUE FOI DITO LOGO DEPOIS (fora do corte): {c.get('depois', '')}...\n\n"
            f"TEXTOS DO CANAL:\ntitulo: {c['titulo']}\ngancho (narrado antes do corte): {c['gancho']}\ncontexto (faixa no topo): {c['contexto']}\n"
            f"capa (texto enorme): {capa}\ncapa_legenda (balão): {c['capa_legenda']}\ndescricao: {c['descricao']}")
    try:
        d = ask_json(SISTEMA, user, temperature=0.2)
    except Exception as e:
        return False, f"revisor indisponível: {str(e)[:120]}"
    for k, v in (d.get("correcoes") or {}).items():
        if k in ("titulo", "gancho", "contexto", "capa_legenda", "descricao") and isinstance(v, str) and v.strip():
            c[k] = titulo_forte(v) if k == "titulo" else v.strip()
        if k == "capa_linhas" and isinstance(v, list) and v:
            try:
                c[k] = [[{"t": str(s["t"]).upper(), "cor": s.get("cor", "branco")} for s in l] for l in v[:2]]
            except Exception:
                pass
    textos = " ".join([c["titulo"], c["gancho"], c["contexto"], c["capa_legenda"], " ".join(s["t"] for l in c["capa_linhas"] for s in l)])
    if PROIBIDAS.search(textos):
        return False, "palavra que derruba anúncio em título/capa/gancho"
    if d.get("saude_ok") is False:
        log(f"[revisar] {c['clip']}: REPROVADO, saúde/substâncias ({str(d.get('motivo', ''))[:120]})")
        return False, "saúde/substâncias: " + str(d.get("motivo", ""))
    if SUBSTANCIAS.search(textos):
        return False, "substância controlada em título/capa/gancho"
    if d.get("corte_ok") is False:
        log(f"[revisar] {c['clip']}: REPROVADO, corte começa ou termina no meio da ideia ({str(d.get('motivo', ''))[:120]})")
        return False, "corte impreciso: " + str(d.get("motivo", ""))
    ok = bool(d.get("aprovado")) and float(d.get("confianca", 0) or 0) >= 0.6
    log(f"[revisar] {c['clip']}: {'aprovado' if ok else 'REPROVADO'} ({d.get('motivo', '')[:120]})")
    return ok, str(d.get("motivo", ""))
