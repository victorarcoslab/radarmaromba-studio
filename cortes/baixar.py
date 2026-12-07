"""Etapa que roda no PC: acha vídeos novos, escolhe os momentos (Gemini) e baixa só os trechos escolhidos."""
from __future__ import annotations
import sys
from datetime import timedelta
import shutil
JS = ["--js-runtimes", "node"] if shutil.which("node") else []
from comum import CFG, BAIXADOS, BRT, agora, de_iso, iso, ler, gravar, log, alerta, sh, ffmpeg_bin
import fontes, escolher


def faltam_hoje(fila: list[dict]) -> dict:
    hoje = agora().astimezone(BRT).date().isoformat()
    falta = dict(CFG["por_dia"])
    for c in fila:
        if c.get("dia") == hoje and c["status"] in ("baixado", "postado", "pronto"):
            falta[c["tipo"]] -= 1
    return falta


def baixar_trecho(c: dict) -> bool:
    out = BAIXADOS / f"{c['clip']}.mp4"
    a, b = max(0, c["inicio"] - 2.0), c["fim"] + 2.0
    c["folga_ini"] = round(c["inicio"] - a, 2)
    h = CFG["altura_download"]
    r = sh([sys.executable, "-m", "yt_dlp", *JS, "-f", f"bv*[height<={h}][vcodec^=avc]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]",
            "--download-sections", f"*{a:.2f}-{b:.2f}", "--force-keyframes-at-cuts", "--merge-output-format", "mp4",
            "--ffmpeg-location", ffmpeg_bin(), "--no-warnings", "--no-part", "-o", str(out),
            f"https://www.youtube.com/watch?v={c['video']}"], timeout=1500, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 200_000:
        log(f"[baixar] {c['clip']} falhou: {(r.stderr or r.stdout)[-300:].strip()}")
        return False
    log(f"[baixar] {c['clip']} ok ({out.stat().st_size // 1_000_000} MB)")
    return True


def main() -> None:
    fila = ler("fila.json", [])
    vistos = ler("vistos.json", {})
    for v in fontes.coletar():
        vistos = ler("vistos.json", {})
        recentes = [c.get("assunto", "") for c in fila if c.get("assunto")]
        try:
            fila.extend(escolher.escolher(v, recentes))
            vistos[v["id"]]["status"] = "escolhido"
        except Exception as e:
            log(f"[escolher] {v['id']} falhou: {e}")
            vistos[v["id"]]["status"] = "aguardando"
        gravar("vistos.json", vistos); gravar("fila.json", fila)
    # o que vale a pena baixar agora: melhores notas entre os momentos novos e ainda frescos
    limite = agora() - timedelta(hours=CFG["idade_max_h"] + 12)
    falta = faltam_hoje(fila)
    hoje = agora().astimezone(BRT).date().isoformat()
    falhas = 0
    for tipo in ("longo", "short"):
        novos = sorted([c for c in fila if c["tipo"] == tipo and c["status"] == "novo" and de_iso(c["publicado"]) > limite],
                       key=lambda c: -c["nota"])
        por_fonte: dict = {}
        for c in novos:
            if falta[tipo] <= 0:
                break
            if por_fonte.get(c["fonte"], 0) >= max(1, CFG["por_dia"][tipo] // 2):   # variedade: não lotar o dia com uma pessoa só
                continue
            if baixar_trecho(c):
                c.update(status="baixado", dia=hoje, baixado_em=iso(agora()))
                falta[tipo] -= 1; por_fonte[c["fonte"]] = por_fonte.get(c["fonte"], 0) + 1
            else:
                c["tentativas"] = c.get("tentativas", 0) + 1; falhas += 1
                if c["tentativas"] >= 3:
                    c["status"] = "falhou"
            gravar("fila.json", fila)
    for c in fila:
        if c["status"] == "novo" and de_iso(c["publicado"]) <= limite:
            c["status"] = "velho"
    gravar("fila.json", fila)
    if falhas >= 3:
        alerta(f"download falhou {falhas} vezes nesta rodada (YouTube pode estar recusando o PC)")
    log(f"[baixar] fim: {sum(1 for c in fila if c['status'] == 'baixado')} trechos baixados esperando edição")


if __name__ == "__main__":
    main()
