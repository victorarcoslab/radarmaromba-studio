# Política de cortes do canal Radar Maromba

Registro das regras que o canal segue e do que foi levantado sobre autorização. Levantado em 2026-12-07.

## De onde vêm os vídeos
Só dos canais oficiais listados em `cortes/config.json` (Renato Cariani, Toguro, Mansão Maromba, Leo Stronda, Rodrigo Góes,
Fabio Giga, Laércio Refundini, Gorgonoid, Paulo Muzy). Julio Balestrin entra pelos vídeos do Renato Cariani em que ele
participa: as lives dele ficam em outra plataforma e o YouTube dele é o canal oficial de cortes
(https://www.youtube.com/@cortesdobalestrin), que não recortamos. Nada de outros canais de cortes, TV ou imprensa.

## Autorização: o que foi encontrado
- Em 2026-12-07 NÃO encontramos liberação pública de cortes (texto na aba Sobre, descrição de vídeo, site ou programa de
  clipadores) de Renato Cariani, Julio Balestrin ou Toguro, nem dos demais. Buscas na web e leitura da aba Sobre dos canais.
- Julio Balestrin mantém canal de cortes oficial próprio, sinal de que ele mesmo explora os cortes.
- O dono do projeto (Victor) pediu o canal mesmo assim. Se algum criador publicar regras ou mandar autorização, colar aqui
  o link e dar peso maior a ele em `cortes/config.json`.
- Consequência: o risco de reclamação de direitos autorais é real. Por isso valem as regras abaixo e a regra 7 (remoção).

## Regras que o canal segue
1. Crédito sempre: nome do canal de origem na tela, e na descrição o título e o link do vídeo completo no minuto do corte.
2. Canal independente: nome, descrição e avisos deixam claro que não é canal oficial. Não usa logotipo nem marca de ninguém.
3. Edição própria em todo vídeo (exigência do YouTube para monetizar conteúdo reutilizado): gancho narrado por nós,
   título e contexto próprios, legenda animada, cortes de silêncio, zooms, capa própria.
4. Fidelidade: título, capa e narração só afirmam o que foi dito no trecho; acusação contra terceiros aparece atribuída a
   quem falou. O revisor automático (`cortes/revisar.py`) reprova o que foge disso.
5. Não recorta Shorts dos canais de origem, propaganda de suplemento, curso, consultoria, cupom ou aposta.
6. Saúde e substâncias (políticas do YouTube de desinformação médica e de drogas): o canal não posta trecho que ensina,
   recomenda ou incentiva anabolizantes, hormônios, SARMs, diuréticos, remédios para emagrecer ou outra substância
   controlada, nem dieta extrema ou conselho de largar tratamento. Trecho de alerta sobre riscos pode entrar. O Gemini é
   instruído a não escolher e o revisor barra (campo `saude_ok` e lista de palavras em título, capa e gancho).
7. Remoção: pedido do titular é atendido na hora (tirar o vídeo do ar e marcar o original como "pulado"). Se um criador
   reclamar, ele sai da lista de fontes.

## Anúncios
Palavrão, violência, sexo e promessa de resultado deixam o vídeo com anúncio limitado. O Gemini não escolhe esses trechos
e o revisor barra palavrão em título, capa e gancho.
