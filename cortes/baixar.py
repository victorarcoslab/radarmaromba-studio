"""Etapa que roda no PC: acha vídeos novos, escolhe os momentos (Gemini) e baixa só os trechos escolhidos."""
from __future__ import annotations
import sys, time
from datetime import timedelta
import shutil
JS = ["--js-runtimes", "node"] if shutil.which("node") else []
from comum import CFG, BAIXADOS, BRT, vaga, agora, de_iso, iso, ler, gravar, log, alerta, sh, ffmpeg_bin


def faltam_hoje(fila: list[dict]) -> dict:
    hoje = agora().astimezone(BRT).date().isoformat()
    if CFG.get("por_dia"):                                        # Victor 15/12: 1 Short + 1 longo por dia; só baixa o que cabe na agenda
        postados = ler("postados.json", [])
        falta = {}
        for k in ("short", "longo"):
            espera = sum(1 for c in fila if c["tipo"] == k and c["status"] in ("baixado", "pronto"))
            n = 0
            while n < 20 and vaga(k, postados, espera + n):
                n += 1
            falta[k] = n
        return falta
    falta = {k: 999 for k in ("short", "longo")}                  # Victor 10/12: sem limite por dia
    for c in fila:
        if c.get("dia") == hoje and c["status"] in ("baixado", "postado", "pronto"):
            falta[c["tipo"]] -= 1
    return falta


class Recusado(Exception):
    """O YouTube está recusando o PC por enquanto. A rodada para e respeita a recusa; a próxima tenta de novo."""


def baixar_trecho(c: dict) -> bool:
    out = BAIXADOS / f"{c['clip']}.mp4"
    a, b = max(0, c["inicio"] - 2.0), c["fim"] + 2.0
    c["folga_ini"] = round(c["inicio"] - a, 2)
    h = CFG["altura_download"]
    r = sh([sys.executable, "-m", "yt_dlp", *JS, "-f", f"bv*[height<={h}][vcodec^=avc]+ba[language^=pt][ext=m4a]/bv*[height<={h}][vcodec^=avc]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]",
            "--download-sections", f"*{a:.2f}-{b:.2f}", "--force-keyframes-at-cuts", "--merge-output-format", "mp4",
            "--ffmpeg-location", ffmpeg_bin(), "--no-warnings", "--no-part", "-o", str(out),
            f"https://www.youtube.com/watch?v={c['video']}"], timeout=1500, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 200_000:
        log(f"[baixar] {c['clip']} falhou: {(r.stderr or r.stdout)[-300:].strip()}")
        t = ((r.stderr or "") + (r.stdout or "")).lower()
        if "sign in to confirm" in t or "cookies for the authentication" in t or "http error 429" in t:
            raise Recusado()
        return False
    log(f"[baixar] {c['clip']} ok ({out.stat().st_size // 1_000_000} MB)")
    return True


def main() -> None:
    fila = ler("fila.json", [])
    # o que vale a pena baixar agora: melhores notas entre os momentos novos e ainda frescos
    limite = agora() - timedelta(hours=CFG["idade_max_h"] + 12)
    falta = faltam_hoje(fila)
    hoje = agora().astimezone(BRT).date().isoformat()
    falhas = 0; recusado = False
    for tipo in ("longo", "short"):
        novos = sorted([c for c in fila if c["tipo"] == tipo and c["status"] == "novo" and (de_iso(c["publicado"]) > limite or c.get("referencia"))],
                       key=lambda c: (-int(bool(c.get("referencia"))), -c["nota"]))
        novos = novos[: CFG.get("max_downloads_rodada", {}).get(tipo, 10)]
        por_fonte: dict = {}
        for c in novos:
            if falta[tipo] <= 0:
                break
            if por_fonte.get(c["fonte"], 0) >= CFG.get("max_por_fonte_rodada", 6) and not c.get("referencia"):
                continue
            try:
                ok = baixar_trecho(c)
            except Recusado:                                     # para a rodada sem gastar tentativa
                recusado = True
                break
            time.sleep(30)                                       # ritmo calmo entre um download e outro
            if ok:
                c.update(status="baixado", dia=hoje, baixado_em=iso(agora()))
                falta[tipo] -= 1; por_fonte[c["fonte"]] = por_fonte.get(c["fonte"], 0) + 1
            else:
                c["tentativas"] = c.get("tentativas", 0) + 1; falhas += 1
                if c["tentativas"] >= 3:
                    c["status"] = "falhou"
            gravar("fila.json", fila)
        if recusado:
            break
    if recusado:
        alerta("o YouTube recusou os downloads do PC nesta rodada; a próxima rodada tenta de novo")
        log("[baixar] YouTube recusou o PC: rodada interrompida sem gastar tentativas")
    for c in fila:
        if c["status"] == "novo" and de_iso(c["publicado"]) <= limite and not c.get("referencia"):
            c["status"] = "velho"
    gravar("fila.json", fila)
    if falhas >= 3:
        alerta(f"download falhou {falhas} vezes nesta rodada (YouTube pode estar recusando o PC)")
    log(f"[baixar] fim: {sum(1 for c in fila if c['status'] == 'baixado')} trechos baixados esperando edição")


if __name__ == "__main__":
    main()
