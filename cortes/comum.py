"""Caminhos, configuração e utilidades comuns do canal de cortes."""
from __future__ import annotations
import json, os, subprocess, sys, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = HERE / "data"            # estado privado (vai criptografado para o ramo `state`)
BAIXADOS = HERE / "baixados"    # trechos brutos (passam do PC para a nuvem como artefato)
WORK = HERE / "work"            # arquivos de trabalho da rodada
FONTES_DIR = HERE / "fontes"
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
BRT = timezone(timedelta(hours=-3))
for d in (DATA, BAIXADOS, WORK):
    d.mkdir(parents=True, exist_ok=True)


def agora() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def de_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ler(nome: str, padrao):
    p = DATA / nome
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return padrao


def gravar(nome: str, obj) -> None:
    (DATA / nome).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def log(*a) -> None:
    msg = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(msg, flush=True)
    try:
        with (DATA / "log.txt").open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d ") + msg + "\n")
    except Exception:
        pass


def alerta(texto: str) -> None:
    """Problema que o pipeline não resolveu sozinho: fica no estado para a thread do Claude ler."""
    log("ALERTA:", texto)
    with (DATA / "alertas.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": iso(agora()), "texto": texto, "resolved": False}, ensure_ascii=False) + "\n")


def sh(cmd: list[str], timeout: int = 1800, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} falhou ({r.returncode}): {(r.stderr or r.stdout)[-900:]}")
    return r


def ffmpeg_bin() -> str:
    """ffmpeg do sistema; no PC (Windows) usa o que vem no pacote imageio-ffmpeg."""
    import shutil
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def recomeco() -> None:
    """config.json "recomeco": quando muda, o estado (fila, vistos, postados, referências) é zerado uma vez."""
    marca = CFG.get("recomeco")
    f = DATA / "recomeco.txt"
    if not marca or (f.exists() and f.read_text().strip() == marca):
        return
    for p in DATA.glob("*.json"):
        p.unlink()
    f.write_text(marca)
    log(f"[recomeco] estado zerado ({marca})")


def modo() -> dict:
    return json.loads((HERE / "modo.json").read_text())


def publicar_de_verdade() -> bool:
    return modo().get("publicar") is True and os.environ.get("DRY_RUN", "0") != "1"


def titulo_forte(t: str, limite: int = 60) -> str:
    """Padrão de título dos cortes (Victor 12/12): TUDO EM MAIÚSCULO, curto e chamativo. Corta na última palavra inteira."""
    t = " ".join(str(t).replace("#shorts", "").replace("#Shorts", "").split()).upper().strip(" -|:")
    if len(t) > limite:
        t = t[:limite].rsplit(" ", 1)[0].rstrip(" ,;:-|")
        soltas = {"E", "DE", "DO", "DA", "DOS", "DAS", "A", "O", "AS", "OS", "QUE", "COM", "NO", "NA", "EM", "PARA", "POR", "UM", "UMA", "SE", "MAS"}
        while " " in t and t.rsplit(" ", 1)[1] in soltas:
            t = t.rsplit(" ", 1)[0].rstrip(" ,;:-|")
    return t


def vaga(tipo: str, postados: list[dict], reservados: int = 0) -> datetime | None:
    """Com "por_dia" no config.json (Victor 15/12: 1 Short + 1 longo por dia): devolve o próximo horário livre do tipo,
    de hoje até "dias_a_frente" dias adiante (hora de Brasília em "hora_brt"), ou None se a agenda já está cheia.
    `reservados` = cortes já baixados/prontos que vão ocupar as primeiras vagas. Sem "por_dia", devolve None."""
    lim = (CFG.get("por_dia") or {}).get(tipo)
    if not lim:
        return None
    hora = (CFG.get("hora_brt") or {}).get(tipo, 18 if tipo == "short" else 11)
    hoje = agora().astimezone(BRT).date()
    for k in range(int(CFG.get("dias_a_frente", 1)) + 1):
        d = hoje + timedelta(days=k)
        n = sum(1 for p in postados if p.get("tipo") == tipo and de_iso(p["publica_em"]).astimezone(BRT).date() == d)
        livres = lim - n
        if livres <= 0:
            continue
        if reservados >= livres:
            reservados -= livres
            continue
        dt = datetime(d.year, d.month, d.day, int(hora), 0, tzinfo=BRT) + timedelta(minutes=30 * (n + reservados))
        return max(dt, (agora() + timedelta(minutes=12)).replace(second=0, microsecond=0))
    return None
