"""Estado privado num repositório público.

Tudo que os agentes produzem (temas, roteiros, memória, métricas, alertas, registros das rodadas) NÃO entra na árvore
pública do git. Fica num único arquivo criptografado (AES-256, chave STATE_KEY que só existe nos segredos) no ramo
`state`, regravado a cada rodada (um commit só, sem histórico). O ramo `state-prev` guarda a versão anterior.

    python nuvem/state.py restore   # baixa e abre o estado por cima da pasta de trabalho
    python nuvem/state.py save      # empacota tudo que não é código nem mídia e envia
"""
from __future__ import annotations
import os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = ("media/", ".git/", "cortes/work/", "cortes/baixados/", "cortes/saida/")


def _key() -> str:
    k = os.environ.get("STATE_KEY", "").strip()
    env = Path(__file__).with_name(".env")
    if not k and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("STATE_KEY="):
                k = line.split("=", 1)[1].strip()
    if len(k) < 24:
        sys.exit("STATE_KEY ausente ou curta demais: o estado não é lido nem gravado")
    return k


def git(*a, check=True, **kw):
    return subprocess.run(["git", "-C", str(ROOT), *a], check=check, capture_output=True, **kw)


def _ssl(mode: str, src: Path, dst: Path):
    subprocess.run(["openssl", "enc", mode, "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", "env:STATE_KEY",
                    "-in", str(src), "-out", str(dst)], check=True, env={**os.environ, "STATE_KEY": _key()})


def restore():
    _key()
    if git("fetch", "-q", "--depth", "1", "origin", "state", check=False).returncode != 0:
        return print("estado: ainda não existe (primeira rodada)")
    with tempfile.TemporaryDirectory() as t:
        enc, tar = Path(t) / "state.enc", Path(t) / "state.tgz"
        enc.write_bytes(git("show", "FETCH_HEAD:state.enc").stdout)
        _ssl("-d", enc, tar)
        subprocess.run(["tar", "xzf", str(tar), "-C", str(ROOT)], check=True)
        n = len(subprocess.run(["tar", "tzf", str(tar)], capture_output=True, text=True).stdout.splitlines())
    print(f"estado: {n} arquivos restaurados")


def save():
    _key()
    files = [f for f in git("ls-files", "--others", "--exclude-standard", "-z").stdout.decode().split("\0")
             if f and not f.startswith(SKIP)]
    if not files:
        return print("estado: nada a guardar")
    with tempfile.TemporaryDirectory() as t:
        lst, tar, enc = Path(t) / "files", Path(t) / "state.tgz", Path(t) / "state.enc"
        lst.write_text("\0".join(files))
        subprocess.run(["tar", "czf", str(tar), "-C", str(ROOT), "--null", "-T", str(lst)], check=True)
        _ssl("-e", tar, enc)
        blob = git("hash-object", "-w", str(enc)).stdout.decode().strip()
        tree = git("mktree", input=f"100644 blob {blob}\tstate.enc\n".encode()).stdout.decode().strip()
        env = {**os.environ, "GIT_AUTHOR_NAME": "studio-bot", "GIT_AUTHOR_EMAIL": "studio-bot@users.noreply.github.com",
               "GIT_COMMITTER_NAME": "studio-bot", "GIT_COMMITTER_EMAIL": "studio-bot@users.noreply.github.com"}
        commit = subprocess.run(["git", "-C", str(ROOT), "commit-tree", tree, "-m", "state"], check=True,
                                capture_output=True, env=env).stdout.decode().strip()
        if git("fetch", "-q", "--depth", "1", "origin", "state", check=False).returncode == 0:
            git("push", "-q", "-f", "origin", "FETCH_HEAD:refs/heads/state-prev", check=False)
        for i in range(3):
            if git("push", "-q", "-f", "origin", f"{commit}:refs/heads/state", check=False).returncode == 0:
                return print(f"estado: {len(files)} arquivos guardados ({enc.stat().st_size // 1024} KB)")
        sys.exit("estado: não consegui enviar o ramo state")


if __name__ == "__main__":
    {"restore": restore, "save": save}[sys.argv[1]]()
