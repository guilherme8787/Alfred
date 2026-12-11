# Erros e orçamento — release 2.3.5

A [release 2.3.5](https://github.com/guilherme8787/Alfred/releases/tag/v2.3.5) foi publicada a partir do commit `9df32e0`. O [CI da revisão](https://github.com/guilherme8787/Alfred/actions/runs/48780423471) passou em todos os jobs, inclusive pacote e T11. Os quatro arquivos publicados foram baixados e os dois pacotes conferidos por SHA-256; o manifesto de atualização coincide com o testado. As lacunas dos outros épicos permanecem registradas abaixo.

## Causa identificada

Ao registrar uma falha, o executor prefixava qualquer erro com a informação de que o provedor havia falhado com o modelo escolhido. O classificador interpretava esse prefixo como rejeição do modelo independentemente do erro real. Além disso, um timeout externo seguido de falha na descoberta do fallback podia terminar como `setup_required`.

## Evidências parciais

- O teste de saldo esgotado verifica que a descoberta local não encobre o limite e que a continuação explícita não duplica o envio. Outro teste funcional compara a mensagem nos quatro destinos sem chamar provedores.
- Timeouts reproduzidos com fakes em Claude, Codex e Só local geraram a mesma mensagem de tempo, sem sugerir troca ou download de modelo, mesmo com fallback ausente nos dois CLIs.
- O cenário de agente com limite de chamadas verifica pausa com margem, arquivo Markdown redigido, retomada sem repetir passos e remoção do arquivo ao excluir a conversa.
- Os testes de orçamento do harness verificam que timeout sem artefato e falha de autenticação não consomem a reserva de chamada. Tempo e custo observados ficam separados do débito, inclusive em resultado misto; outras falhas antes da geração ainda precisam de classificação confiável.
- Na árvore integrada com a migração, `python3 -m unittest discover -s tests -p 'teste_*.py'` passou em 499 testes; no diretório `harness`, `PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py'` passou em 381 testes, com 8 pulados.
- O build e o typecheck passaram com Node 22; o teste de Markdown registrou 38 verificações.
- O T10 com provedores falsos passou com 20 passos na árvore integrada, incluindo comparação literal da mensagem de limite nos quatro destinos, turno não enviado, gravação dos três limites, continuação inline e apresentação de handoff.
- O T11 passou com 20 passos em cada pacote 2.3.5 preparado offline (AppImage e `.deb`), com `PATH` vazio no aplicativo e sem Python do sistema. Os pacotes incluem LICENSE, NOTICE e THIRD_PARTY_LICENSES.txt.
- A pausa foi verificada com controlador falso e com o controlador real em repositório temporário. Um agente com modelo falso iniciou a esteira real, avançou até a margem de orçamento, gerou handoff e checkpoint vinculados e retomou até concluir sem repetir o passo de esteira; nenhuma chamada externa foi usada.
- Auto-update testado offline com servidor loopback e os artefatos preparados para 2.3.5: o AppImage 2.3.4, conferido pelo SHA-256 publicado, recusou o pacote adulterado pelo SHA-512 sem alterar o anterior; com o pacote íntegro, baixou e aplicou a 2.3.5 ao sair.
- Smoke real isolado: uma chamada em Só local ao Ollama `ministral-3:bench-32k`, para verificar a primeira resposta do backend; respondeu `4.` em 5,0 s, custo US$ 0. Banco e configuração temporários, CLIs externos substituídos por `/bin/false`; nenhuma chamada externa foi feita.

## Exemplo de handoff gerado no teste

Arquivo efetivamente gerado em uma execução com modelo falso; o segredo de teste no objetivo foi redigido e o caminho temporário foi substituído por `<pasta-temporária>`:

```md
# Handoff por limite

## Objetivo
Criar a skill OCR [REDACTED]

## Estado atual
Plano pl-e3859341423f: interrompido; destino local.

## Passos e evidências
- 1. Descobrir nesta máquina: opencode, tesseract (programa, versão, configuração, exemplos) — concluido
- 2. Resumir o objetivo — concluido
- 3. Resumir de novo — concluido
- 4. Criar o SKILL.md — falhou
  - explicacao: budget da conversa próximo do limite; pausa segura

## O que falta, em ordem
- 4. Criar o SKILL.md (falhou)

## Arquivos alterados
Pasta de trabalho: <pasta-temporária>
- Nenhum registrado.

## Comandos e testes registrados
- Nenhum registrado.

## Decisões registradas
- Nenhuma registrada.

## Próximo passo
Criar o SKILL.md

## Retomada
Na mesma conversa, ajuste o limite e retome o plano a partir do passo pendente.

## Limites e destino
Destino: local.
Chamadas: 4 / 5; tempo observado: 0.006 s; tempo debitado: 0.005696531989087816 / 300.0 s; custo debitado conhecido: 0.0; chamadas com custo desconhecido: 0; teto de custo: None; preset: nenhum.
```

## Backlog explícito

- Indicador de progresso e tempo decorrido durante geração local longa: fora desta rodada.
- A origem de valores antigos não era registrada: deixar o padrão `5` e escolher `5` produziam o mesmo arquivo. Por decisão expressa do operador, a migração libera uma vez valores sem origem comprovada e preserva os marcados explicitamente; configurações fornecidas por `--harness-config` não são alteradas. Uma intenção persistida permite retomar após interrupção e uma dica informa o que mudou.
- A contabilidade diária separa tentativas observadas de chamadas debitadas para falhas identificadas antes da geração. Novos resultados registram custo por tentativa para separar resultados mistos; registros anteriores sem essa informação mantêm tratamento conservador.
- Concluir os demais épicos, incluindo os impedimentos específicos registrados abaixo.
- Concluir os demais épicos do plano mestre.
- TASK-03: a auditoria encontrou resultados e extras do harness nomeados por hash de `request_id`, sem índice reverso por conversa; chamadas diretas podem usar `conversation_id` com `request_id` arbitrário, que não fica ligado a um turno no SQLite. Sem esse vínculo, apagar por prefixo de turno não prova eliminação completa e pode deixar resíduos. A exclusão completa requer um índice de associação e tratamento dos dados antigos antes de ser declarada concluída.
- TASK-05: o harness só decide recusa, política e validação depois de receber o artefato; publicar deltas antes dessa decisão poderia expor conteúdo de um resultado que o contrato não permite entregar. O redator também reconhece padrões que atravessam fragmentos, incluindo chaves privadas multilinha. É necessário um contrato de streaming que preserve essas garantias antes de emitir texto ao renderer.

A escolha de liberar valores ambíguos resolve a migração operacional sem inventar uma origem histórica. Os testes específicos cobrem preservação explícita, execução única, concorrência cooperativa, interrupção antes e depois da gravação, arquivo externo e aviso em caso de falha; a validação local integrada, o CI da revisão, a publicação e a prova de atualização passaram. Alterações simultâneas feitas por versões antigas ou editores externos que ignorem a trava não são serializadas; a atualização deve ocorrer com as instâncias antigas encerradas.

A exclusão também remove os registros de `ajustes` associados à conversa dentro da transação, com teste de isolamento entre conversas. As cópias de pontos de retorno e a associação dos arquivos legados do harness continuam pendentes; a exclusão completa ainda não foi declarada.
