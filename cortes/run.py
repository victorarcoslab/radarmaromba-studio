"""Rodada do canal de cortes.

    python cortes/run.py descobrir  # no PC: vídeos novos (RSS) -> baixa só o áudio
    python cortes/run.py escolher   # na nuvem: transcreve (whisper) -> o Gemini escolhe os momentos
    python cortes/run.py baixar     # no PC: baixa só os trechos escolhidos
    python cortes/run.py produzir   # na nuvem: revisa, edita, faz capa, posta agendado
"""
from __future__ import annotations
import json, os, shutil, subprocess, sys, traceback
from datetime import timedelta
from pathlib import Path
from comum import BAIXADOS, CFG, DATA, HERE, WORK, sh, agora, de_iso, iso, ler, gravar, log, alerta, publicar_de_verdade


def _recursos(clip: str) -> None:
    """Disco e memória livres antes de cada corte (para achar gargalo quando a máquina cai)."""
    try:
        livre = shutil.disk_usage(str(HERE)).free / 2**30
        mem = {l.split(":")[0]: int(l.split()[1]) / 2**20 for l in open("/proc/meminfo") if l.startswith(("MemAvailable", "MemTotal"))}
        log(f"[produzir] {clip}: começa; disco livre {livre:.1f} GB, memória livre {mem.get('MemAvailable', 0):.1f} de {mem.get('MemTotal', 0):.1f} GB")
    except Exception:
        log(f"[produzir] {clip}: começa")


def _guarda_estado() -> None:
    """Grava o estado a cada corte: se a máquina cair no meio, o que já foi feito (e o log) não se perde."""
    if (HERE / ".env").exists():
        subprocess.run([sys.executable, str(HERE / "state.py"), "save"], capture_output=True)


def produzir() -> None:
    import editar, revisar, publicar, capa
    fila = ler("fila.json", [])
    postados = ler("postados.json", [])
    saida = DATA / "amostras"; saida.mkdir(exist_ok=True)
    if publicar_de_verdade() and publicar.pronto():
        publicar.sincronizar(postados); gravar("postados.json", postados)
    feitos = 0; sem_cota = False
    for c in sorted(fila, key=lambda x: x.get("fim", 0) - x.get("inicio", 0)):   # os mais curtos primeiro: um longo pesado não segura os outros
        if c["status"] != "baixado":
            continue
        if sem_cota:                                             # cota do YouTube acabou: volta para a fila e baixa de novo depois
            c["status"] = "novo"; continue
        src = BAIXADOS / f"{c['clip']}.mp4"
        if CFG.get("por_dia") and publicar_de_verdade() and publicar.pronto():
            try:
                publicar.proximo_horario(c["tipo"], postados)
            except publicar.SemVaga:                             # limite por dia: agenda cheia, o corte volta para a fila
                log(f"[produzir] {c['clip']}: agenda de {c['tipo']} cheia (limite por dia), fica para depois")
                c["status"] = "novo"; src.unlink(missing_ok=True); continue
        _recursos(c["clip"])
        if not src.exists():
            c["status"] = "novo" if c.get("tentativas", 0) < 3 else "falhou"   # artefato não chegou: baixa de novo
            c["tentativas"] = c.get("tentativas", 0) + 1
            continue
        try:
            if c.get("legenda") != "conferida":                  # legenda sem conferência com o áudio não vai ao ar
                c.update(status="reprovado", motivo="legenda não conferida com o áudio"); gravar("fila.json", fila); continue
            if not c.get("revisado"):                            # o revisor normalmente já passou na etapa escolher
                ok, motivo = revisar.revisar(c)
                if not ok:
                    c.update(status="reprovado", motivo=motivo); gravar("fila.json", fila); continue
            veiculo = capa.de_terceiros(str(src))
            if veiculo:
                c.update(status="reprovado", motivo=f"imagem de terceiros: {veiculo}")
                log(f"[produzir] {c['clip']}: REPROVADO, programa de {veiculo} (o canal só corta material próprio deles)")
                gravar("fila.json", fila); continue
            info = editar.editar(c, src)
            lim = 178 if c["tipo"] == "short" else 15 * 60
            if info["duracao"] > lim or info["duracao"] < 20:
                c.update(status="reprovado", motivo=f"duração final {info['duracao']} s fora do limite"); continue
            shutil.copy(info["capa"], saida / f"{c['clip']}.jpg")       # a capa fica no estado para conferência
            c["duracao_final"] = info["duracao"]
            if os.environ.get("AMOSTRAS") == "1":                # vídeo reduzido para conferência no ramo `amostras`
                am = HERE / "saida"; am.mkdir(exist_ok=True)
                sh(["ffmpeg", "-y", "-loglevel", "error", "-i", info["video"], "-vf", "scale=-2:640" if c["tipo"] == "short" else "scale=-2:480",
                    "-t", "100", "-c:v", "libx264", "-preset", "veryfast", "-crf", "31", "-c:a", "aac", "-b:a", "48k", am / f"{c['clip']}.mp4"])
                shutil.copy(info["capa"], am / f"{c['clip']}.jpg")
                (am / f"{c['clip']}.json").write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
            if not publicar_de_verdade() or not publicar.pronto():
                c.update(status="pronto", pronto_em=iso(agora()))
                log(f"[produzir] {c['clip']} pronto (ensaio, não postado): {c['titulo']}")
            else:
                quando = publicar.proximo_horario(c["tipo"], postados)
                if str(c.get("capa_revisao", "")).startswith("REPROVADA"):   # Victor 10/12: thumbnail SEMPRE; a revisão só registra
                    log(f"[produzir] capa de {c['clip']} com ressalva da revisão: {c['capa_revisao'][:160]}")
                r = publicar.enviar(Path(info["video"]), Path(info["capa"]), c, quando)
                c.update(status="postado", youtube_id=r["id"], publica_em=iso(quando), capa_ok=r["capa"])
                postados.append({"clip": c["clip"], "tipo": c["tipo"], "youtube_id": r["id"], "publica_em": iso(quando), "titulo": c["titulo"],
                                 "fonte": c["fonte"], "video": c["video"], "assunto": c.get("assunto", ""), "capa_ok": r["capa"]})
                gravar("postados.json", postados)
                log(f"[produzir] {c['clip']} postado {r['id']} para {iso(quando)} capa={r['capa']} {r.get('capa_erro', '')}")
                if not r["capa"] and c["tipo"] == "longo":
                    alerta(f"capa recusada no longo {r['id']}: {r.get('capa_erro', '')} (canal precisa de verificação por telefone)")
            feitos += 1
        except Exception as e:
            traceback.print_exc()
            if "quotaExceeded" in str(e) or "uploadLimitExceeded" in str(e) or "exceeded the number of videos" in str(e):
                alerta(f"cota de envio do YouTube esgotada; {c['clip']} e o resto voltam para a fila")
                c["status"] = "novo"; sem_cota = True
                gravar("fila.json", fila); src.unlink(missing_ok=True); continue
            c["tentativas"] = c.get("tentativas", 0) + 1
            if c["tentativas"] >= 2:
                c.update(status="falhou", motivo=str(e)[:300]); alerta(f"{c['clip']} falhou na edição/postagem: {str(e)[:200]}")
        gravar("fila.json", fila)
        shutil.rmtree(HERE / "work" / c["clip"], ignore_errors=True)   # libera o disco antes do próximo
        src.unlink(missing_ok=True)
        _guarda_estado()
    # limpeza: a fila guarda 10 dias; palavras só enquanto precisa
    corte = agora() - timedelta(days=10)
    fila = [c for c in fila if de_iso(c["publicado"]) > corte]
    for c in fila:
        if c["status"] in ("postado", "velho", "falhou", "reprovado"):
            c.pop("palavras", None)
    gravar("fila.json", fila)
    vistos = ler("vistos.json", {})
    gravar("vistos.json", {k: v for k, v in vistos.items() if de_iso(v.get("publicado", iso(agora()))) > corte})
    log(f"[produzir] fim: {feitos} vídeos nesta rodada")


def escolher_etapa() -> None:
    import escolher, transcrever, referencias
    refs = referencias.pendentes_por_video()
    fila = ler("fila.json", [])
    vistos = ler("vistos.json", {})
    from comum import CFG
    fontes = {f["id"]: f for f in CFG["fontes"]}
    for vid, v in vistos.items():
        if v.get("status") != "audio":
            continue
        audio = BAIXADOS / f"audio_{vid}.m4a"
        if not audio.exists():
            v["status"] = "aguardando"; continue
        try:
            palavras = transcrever.transcrever(audio)
            video = {"id": vid, "titulo": v.get("titulo", ""), "duracao": v.get("duracao", 0), "publicado": v["publicado"],
                     "fonte": fontes.get(v.get("fonte_id"), {"nome": v.get("fonte", ""), "arroba": ""}), "palavras": palavras, "audio": audio,
                     "referencias": refs.get(vid, [])}
            if len(palavras) < 200:
                v.update(status="pulado", motivo="quase sem fala")
            else:
                fila.extend(escolher.escolher(video, [c.get("assunto", "") for c in fila if c.get("assunto")]))
                v["status"] = "escolhido"
                if refs.get(vid):
                    referencias.marcar(vid, "feito")
        except Exception as e:
            traceback.print_exc()
            v["tentativas"] = v.get("tentativas", 0) + 1
            v["status"] = "aguardando" if v["tentativas"] < 3 else "pulado"
            log(f"[escolher] {vid} falhou: {str(e)[:200]}")
        audio.unlink(missing_ok=True)
        gravar("vistos.json", vistos); gravar("fila.json", fila)
    log(f"[escolher] fim: {sum(1 for c in fila if c['status'] == 'novo')} momentos novos na fila")


if __name__ == "__main__":
    etapa = sys.argv[1]
    if etapa == "referencias":
        from comum import recomeco
        recomeco()
        try:
            import referencias; referencias.atualizar()
        except Exception:
            traceback.print_exc()
    elif etapa == "descobrir":
        import fontes; fontes.coletar()
    elif etapa == "escolher":
        escolher_etapa()
    elif etapa == "baixar":
        import baixar; baixar.main()
    elif etapa == "produzir":
        produzir()
    else:
        sys.exit("uso: run.py referencias|descobrir|escolher|baixar|produzir")
