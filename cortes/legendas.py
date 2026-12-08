"""Legenda fiel ao que foi falado. Duas etapas, só nos trechos escolhidos:
1) fino(): transcreve de novo o trecho com o modelo grande do whisper (large-v3-turbo) e vocabulário de nomes;
2) conferir_com_audio(): o Gemini OUVE o áudio do trecho e corrige linha a linha o que o whisper errou.
O modelo pequeno continua servindo só para achar os assuntos no vídeo inteiro."""
from __future__ import annotations
import os, subprocess
from pathlib import Path
from comum import CFG, WORK, log

_modelo = None
VOCAB = ("Renato Cariani, Julio Balestrin, Julião, Toguro, Mansão Maromba, Leo Stronda, Rodrigo Góes, Fabio Giga, Laércio Refundini, "
         "Gorgonoid, Paulo Muzy, Ramon Dino, Gabriel Coxinha, Kaique Cerveny, Jorlan Vieira, Max Titanium, Integralmédica, Growth, Ironberg, "
         "Mr. Olympia, Classic Physique, Men's Physique, Arnold Classic, IFBB, bodybuilder, fisiculturismo, musculação, hipertrofia, shape, "
         "bulking, cutting, off season, pré-treino, whey protein, creatina, cardio, HIIT, drop set, bi-set, supino, agachamento, leg press, "
         "stiff, remada, rosca, tríceps, bíceps, deltoide, quadríceps, posterior de coxa, panturrilha, glúteo, dorsal, peitoral, macros, "
         "carboidrato, proteína, déficit calórico, superávit, TMB, maromba, monstro, frango, treino, dieta")


TROCAS = {"Careani": "Cariani", "Kariani": "Cariani", "Carriani": "Cariani", "Balestrim": "Balestrin", "Ballestrin": "Balestrin", "Togoro": "Toguro", "Toguru": "Toguro", "Mussi": "Muzy", "Musi": "Muzy"}


def _nome(w: str) -> str:
    nu = w.rstrip(".,!?;:")
    return TROCAS[nu] + w[len(nu):] if nu in TROCAS else w


def _pcm(audio: Path, ini: float, dur: float):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ini:.2f}", "-t", f"{dur:.2f}", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def fino(audio: Path, ini: float, fim: float) -> list[dict]:
    """Palavras do trecho [ini, fim] com tempos ABSOLUTOS do vídeo, pelo modelo grande."""
    global _modelo
    from faster_whisper import WhisperModel
    if _modelo is None:
        _modelo = WhisperModel(os.environ.get("WHISPER_FINO", "large-v3-turbo"), device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    a = max(0.0, ini - 0.4)
    segs, _ = _modelo.transcribe(_pcm(audio, a, fim - a + 0.4), language="pt", beam_size=5, word_timestamps=True, vad_filter=True,
                                 condition_on_previous_text=False, initial_prompt="Conversa brasileira sobre musculação, treino e dieta. " + VOCAB)
    out = []
    for s in segs:
        for w in s.words or []:
            t = w.word.strip()
            if t and ini - 0.15 <= w.start + a <= fim + 0.05:
                out.append({"t": round(w.start + a, 2), "f": round(min(w.end + a, fim + 0.3), 2), "w": _nome(t)})
    return out


SIS = """Você revisa legendas de vídeos brasileiros de musculação e fitness OUVINDO o áudio. Recebe o áudio de um trecho e a transcrição automática
dividida em linhas numeradas. Para cada linha, compare com o que a pessoa REALMENTE fala e corrija só o que está errado:
palavra trocada, nome próprio errado, palavra faltando ou sobrando, concordância que não é a que foi dita.
Regras: escreva exatamente o que foi falado (não resuma, não embeleze, não censure, não traduza); não mude a ordem; não junte nem divida
linhas; não mova palavras de uma linha para outra; mantenha a pontuação natural. Linha que já está certa não entra na resposta.
JSON: {"linhas": {"3": "texto corrigido da linha 3", "7": "..."}}"""


def _n(s: str) -> str:
    import re
    return " ".join(re.sub(r"[^\wà-úÀ-Ú ]", " ", s.lower()).split())


def _conservadora(orig: str, nova: str, vizinhas: str) -> bool:
    """Só aceita correção pequena: troca de palavra ou nome. Reescrita, corte ou texto puxado da linha vizinha fica de fora
    (o whisper grande já acerta a frase; o Gemini só serve para nome próprio e palavra trocada)."""
    import difflib
    a, b = _n(orig).split(), _n(nova).split()
    if not b or abs(len(a) - len(b)) > 2:
        return False
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    iguais = sum(x.size for x in sm.get_matching_blocks())
    if iguais < 0.7 * len(a):
        return False
    for tag, i1, i2, j1, j2 in sm.get_opcodes():                 # palavras novas que já estão na linha vizinha = texto arrastado
        if tag in ("insert", "replace") and j2 - j1 >= 2 and " ".join(b[j1:j2]) in vizinhas:
            return False
        borda = i1 == 0 or i2 == len(a)
        if tag in ("insert", "delete") and (borda or (i2 - i1) + (j2 - j1) > 1):   # nada entra ou sai nas pontas da linha
            return False
        if tag == "replace" and abs((i2 - i1) - (j2 - j1)) > 1:
            return False
    return True


def _linhas(palavras: list[dict], n: int = 9) -> list[list[dict]]:
    out, g = [], []
    for p in palavras:
        g.append(p)
        if len(g) >= n or p["w"][-1:] in ".?!":
            if len(g) >= 4 or len(g) >= n:
                out.append(g); g = []
    if g:
        out.append(g)
    return out


def conferir_com_audio(palavras: list[dict], audio: Path, bloco_s: float = 240.0) -> list[dict]:
    """Devolve as palavras corrigidas pelo Gemini ouvindo o áudio (tempos mantidos por linha). Em falha, devolve as originais."""
    if not palavras:
        return palavras
    from llm import ask_json
    WORK.mkdir(parents=True, exist_ok=True)
    linhas = _linhas(palavras)
    novas, trocas, recusadas, i = [], 0, 0, 0
    while i < len(linhas):
        j = i
        while j < len(linhas) and linhas[j][-1]["t"] - linhas[i][0]["t"] < bloco_s:
            j += 1
        bloco = linhas[i:j]
        a = max(0.0, bloco[0][0]["t"] - 0.5); b = bloco[-1][-1].get("f", bloco[-1][-1]["t"] + 0.6) + 0.5
        mp3 = WORK / "conferir.mp3"
        corr = {}
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(audio), "-ac", "1", "-ar", "16000", "-b:a", "40k", str(mp3)], check=True)
            user = "TRANSCRIÇÃO AUTOMÁTICA (nomes que costumam aparecer: " + VOCAB + ")\n" + "\n".join(f"{k + 1}: {' '.join(p['w'] for p in l)}" for k, l in enumerate(bloco))
            corr = (ask_json(SIS, user, images=[str(mp3)], temperature=0.0, forte=True) or {}).get("linhas") or {}
        except Exception as e:
            log(f"[legendas] conferência com áudio indisponível ({str(e)[:100]}); fica a transcrição do whisper")
        for k, l in enumerate(bloco):
            txt = str(corr.get(str(k + 1), "")).strip()
            orig = " ".join(p["w"] for p in l)
            viz = " ".join(_n(" ".join(p["w"] for p in bloco[q])) for q in (k - 1, k + 1) if 0 <= q < len(bloco))
            if not txt or txt == orig or not _conservadora(orig, txt, viz):
                recusadas += bool(txt and txt != orig)
                novas.extend(l); continue
            ws = txt.split()
            t0 = l[0]["t"]; t1 = l[-1].get("f", l[-1]["t"] + 0.5)
            if len(ws) == len(l):                              # mesma quantidade de palavras: cada uma mantém o seu tempo
                novas.extend({**p, "w": w} for p, w in zip(l, ws))
            else:                                              # quantidade mudou: reparte o tempo da linha pelo tamanho das palavras
                tot = sum(len(w) + 1 for w in ws); ac = 0
                for w in ws:
                    ini = t0 + (t1 - t0) * ac / tot; ac += len(w) + 1
                    novas.append({"t": round(ini, 2), "f": round(t0 + (t1 - t0) * ac / tot, 2), "w": w})
            trocas += 1
        i = j
    log(f"[legendas] {len(linhas)} linhas conferidas com o áudio, {trocas} corrigidas, {recusadas} correções recusadas por mexerem demais")
    return novas
