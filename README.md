# radarmaromba-studio

Canal independente de cortes "Radar Maromba" (@RadarMarombaCortes): acha vídeos novos dos canais de origem, escolhe os momentos
com o Gemini, baixa os trechos (executor do GitHub no PC), edita, legenda, faz a capa, revisa e agenda no YouTube
(GitHub Actions). 5 cortes longos + 3 Shorts por dia. Mesma base do repositório cortelivre-studio.

- Tudo em `cortes/` e `.github/workflows/cortes.yml`.
- Liga/desliga: `cortes/modo.json` (`ativo`, `publicar`).
- Ensaio sem postar: mudar `cortes/rodar.json` num ramo `claude/...` (amostras no ramo `amostras`).
- Regras e autorização: `POLITICA_CORTES.md`.
