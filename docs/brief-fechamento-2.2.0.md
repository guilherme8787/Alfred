# Alfred — fechamento 2.2.0 (licença, lacuna 3, N1, N3 e verificações)

Brief do operador, recebido em 2026-12-06 (registrado como veio; acréscimo final do operador no fim).

Execute até acabar, sem parar para decisões. Registre decisões menores em `docs/decisoes-execucao.md`. Só
bloqueio externo real documentado interrompe um bloco. Merge no `main` ao fechar cada item, push e CI verde
(incluindo o job `pacote`). Ao final, publique a release v2.2.0 e entregue o relatório no formato da última seção.

Contexto: a Fase S está entregue e auditada (v2.1.2 recomendada, 580 testes verdes, lacunas 1, 2, 4, 5, 7, 13, 16,
17, 18 e 19 fechadas). Esta rodada fecha o que sobrou: a licença, a lacuna 3 e as lacunas novas N1 e N3 do
relatório da Fase S, mais três verificações menores. Não reabra blocos fechados além do que estes itens tocarem.

## 1. Licença (lacuna 21) — decisão do operador

O projeto é distribuído sob a licença **Apache-2.0**, copyright de **Guilherme**. Crie o arquivo `LICENSE` com o
texto oficial da Apache-2.0, inclua o aviso de copyright no apêndice da licença ("Copyright 2026 Guilherme"), cite
a licença no README (substituindo "Sem licença definida ainda") e na tela Sobre, e confirme que nenhuma dependência
distribuída conflita com ela; registre qualquer conflito em "Lacunas e pontas soltas". Se houver avisos de
terceiros a preservar, inclua o arquivo `NOTICE` mínimo exigido e registre a escolha em `docs/decisoes-execucao.md`.

## 2. Lacuna 3 — agente, skills e supervisora com IA real

O teto de smoke passa a **10 chamadas externas/CLI reais no acumulado** (5 já usadas, restam 5; runtimes locais
fora do teto, mas registrados). Feche a lacuna 3 com provas reais, cada uma registrada com destino, finalidade e
custo ou "desconhecido":

- **Agente no Livre com Claude real**: um turno de agente que edita um arquivo num repositório de teste, roda os
  testes e depois "desfaz isso" restaura — sem nenhuma aprovação pedida.
- **Agente no Livre com Codex real**: o mesmo fluxo, ou um turno de revisão com diff recolhível, se o Codex estiver
  disponível.
- **Skill real**: uma skill local habilitada redirecionada a um destino real, com a proveniência registrada e a
  precedência respeitada (skill é dado, nunca autorização).
- **Supervisora real**: um objetivo delegado com trabalhador real e juiz de outro modelo (o juiz pode ser local),
  com pelo menos uma rodada de julgamento registrada; se reprovar, o retrabalho com o feedback específico também
  fica registrado.

Se alguma prova não couber no teto ou um CLI não estiver disponível, registre o erro exato e o que falta, sem
declarar a lacuna fechada.

## 3. N1 — ponto de retorno cobre efeitos de comandos

- Quando a pasta for um repositório git, guarde um checkpoint antes dos comandos do agente (por exemplo
  `git stash create` com o índice, sem tocar na árvore de trabalho nem no histórico da pessoa) e restaure a partir
  dele no "desfaz isso".
- Sem git, guarde uma cópia dos arquivos da pasta antes dos comandos do agente, com limite de tamanho registrado e
  aviso claro quando a cópia for parcial.
- "Desfaz isso" passa a cobrir escrita direta e efeitos de comando; quando algo não puder ser desfeito (efeito
  externo, arquivo fora da pasta), a conversa diz exatamente o que ficou de fora.
- Teste novo (TS2 ampliado): um comando do agente apaga um arquivo dentro da pasta e "desfaz isso" restaura o
  arquivo; um gerador reescreve um arquivo e o desfazer volta ao conteúdo anterior.

## 4. N3 — classificador de recusa ligado por padrão

- Quando houver um modelo local detectado que não seja de embedding (o mesmo critério dos destinos de recusa de
  fábrica), o classificador semântico local fica ligado por padrão, sem exigir `harness.json`. Quem configurou
  continua com o que configurou.
- Sem modelo local, o comportamento atual continua: resposta visível e saídas discretas, sem bloquear a conversa.
- Em Opções, o estado do classificador fica visível (ligado com qual modelo, ou desligado e por quê), com um toque
  para desligar.
- Teste: soft refuse simulada sem `harness.json`, com classificador presente (fake no CI), cai como `soft` e
  oferece as saídas inline; uma prova com modelo local real fica registrada no smoke local.

## 5. Verificações menores

- **Ambiente dos comandos (2.1.1)**: prove com teste nomeado por caminho que nenhuma variável
  `ALFRED_*`/`HARNESS_*` chega também às esteiras e ao terminal do modo Protegido, não só aos comandos do
  Livre/Equilibrado. Se algum caminho escapar do filtro, corrija na causa.
- **Listagem de pasta (2.1.2)**: documente a lista de exclusão de segredos (nomes e padrões que ficam fora da
  listagem enviada ao modelo), com teste cobrindo pelo menos `.env`, chave privada (`*.pem`, `id_rsa`) e os dados do
  próprio Alfred; a conversa mostra quantos nomes foram enviados e quantos ficaram de fora.
- **CI no commit de documentação**: o commit do relatório da Fase S (`712d794`) não tem run listada. Se o
  `ci-offline` deveria rodar em todo push no `main`, corrija o gatilho; se docs estão fora de propósito, registre o
  `paths-ignore` como decisão.
- **N5**: o modelo local padrão passa a ser redetectado sem reiniciar o app (na abertura de Opções ou
  periodicamente), ou registre a limitação como aceita com o motivo.

## Regras

- Testes novos só funcionais; a suíte existente (580) continua verde como baseline, sem apagar testes de segurança,
  idempotência, orçamento ou sandbox.
- Smoke real dentro do teto de **10** chamadas acumuladas; cada chamada registrada com destino, finalidade e custo
  ou "desconhecido". Runtimes locais fora do teto, registrados.
- Nada de UI em navegador; o renderer continua sem acesso direto ao backend (proxy IPC com allowlist no processo
  principal). As guardas internas (token no processo principal, loopback, sandbox sempre sem rede/privilégio/socket,
  segredos fora de comandos, memória, snapshots e índices) não afrouxam.
- O app continua sem instalar nada sozinho; downloads de modelo ou imagem só pelo agente nesta rodada, se faltarem
  para as provas.
- A lacuna 6 (manifesto sem assinatura própria) fica registrada como aceita por ora pelo operador: confiança = TLS do
  GitHub + SHA-512. Não implemente infraestrutura de chave nesta rodada.

## Release e relatório final

- Publique a release v2.2.0 (AppImage, .deb, `latest-linux.yml` e `SHA256SUMS`) e prove o auto-update a partir da
  v2.1.2, como nas fases anteriores. As notas da 2.1.2 apontam para a 2.2.0.
- Relatório em `docs/relatorio-fechamento-2.2.0.md`: evidências por item (1–5), contagem de testes por suíte somando
  o total, registro do smoke dentro do teto, e a seção "Lacunas e pontas soltas" com o estado atualizado de cada
  lacuna anterior (1–21 e N1–N8) e qualquer lacuna nova desta rodada.

## Acréscimo do operador

Ao final, deixar a release publicada e, no README do projeto, instruções de instalação e de execução local; executar
o app localmente. O ícone da bandeja deve ser apenas a silhueta branca do ícone atual.
