# Revisão adversarial — Codex CLI 0.164.0, modelo `gpt-6-luna`

Executada em worktree isolado e destacado (`--sandbox read-only --ephemeral`), sobre o diff
`d50d711..3ea435d` (branch `feat/fechar-lacunas-harness`). Chamada real 3/10. Revisão e casos
de borda foram pedidos na mesma chamada para economizar cota. O relatório abaixo é o texto do Codex,
sem edição; a resposta do implementador vem depois dele.

---

### [MÉDIO] Mesmo `request_id` reaproveitado com outro conteúdo recebe resultado antigo

**Evidência:** [harness.py](harness/src/harness/orchestration/harness.py:252) deduplica apenas por `req:` + `request_id`. [store.py](harness/src/harness/integration/store.py:125) devolve o resultado salvo sem comparar subtask, contexto ou conversa.

**Cenário:** um cliente envia `request_id="r1"` com uma tarefa e depois reutiliza `"r1"` para outra tarefa, por engano ou após alteração de contexto. A segunda chamada recebe o resultado da primeira sem executar a nova tarefa e sem erro de conflito.

**Correção sugerida:** persistir junto ao resultado um digest canônico dos campos relevantes e rejeitar a reutilização da chave quando o digest divergir.

### [MÉDIO] Modo offline pode enviar dados ao classificador semântico remoto configurado

**Evidência:** [composition.py](harness/src/harness/integration/composition.py:149) monta o backend do detector a partir de `runtime_endpoints` sem verificar `frontier_enabled` ou `external_send`. O detector é chamado com `self.ctx.task` e o texto da resposta em [harness.py](harness/src/harness/orchestration/harness.py:146).

**Cenário:** operador configura o detector semântico apontando a um endpoint Ollama remoto ou modelo cloud e inicia Alfred em `offline`. O frontier fica desativado, mas ao classificar uma resposta local o detector ainda pode transmitir a tarefa e a resposta ao endpoint.

**Correção sugerida:** em privado/offline, desativar detector remoto ou validar endpoint e modelo como comprovadamente locais antes de usá-los; falhar fechado quando não for possível verificar.

### [BAIXO] `/healthz` divulga metadados mesmo quando `ALFRED_TOKEN` está configurado

**Evidência:** [alfred.py](alfred.py:1699) responde a `/healthz` antes da verificação de token em [alfred.py](alfred.py:1728). A resposta inclui modo, provedores com chave configurada, modelos, resumo do histórico, atividade e contadores ([alfred.py](alfred.py:1704)).

**Cenário:** cliente sem token, mas com acesso à porta do Alfred, consulta `/healthz` e enumera provedores configurados e dados operacionais. Não obtém as chaves em si, mas a rota expõe mais do que um sinal mínimo de disponibilidade.

**Correção sugerida:** limitar a resposta pública a estado/versão, ou exigir token para os campos operacionais.

### [BAIXO] Configuração inicial do diretório de estado não corrige permissões existentes

**Evidência:** [store.py](harness/src/harness/integration/store.py:39) cria diretórios com `mode=0o700`, mas `mkdir(..., exist_ok=True)` não altera permissões de um diretório já existente. Em contraste, [alfred_harness.py](alfred_harness.py:160) aplica `chmod` à pasta de estado principal, mas não corrige os subdiretórios `choices`, `results` e `budgets` já existentes.

**Cenário:** uma instalação anterior criou `choices/` ou `results/` com permissão de leitura para grupo/outros. Após atualização, arquivos novos podem ser privados, mas os registros antigos com contexto e resultados continuam acessíveis a outros usuários locais.

**Correção sugerida:** aplicar `chmod 0700` aos diretórios de persistência existentes e verificar permissões antes de ler ou gravar.

## Sem achado

- **Concorrência e escolhas repetidas/diferentes:** o store usa criação exclusiva para travar request IDs e consumir escolhas; `resume_with_choice` devolve resultado em replay igual e rejeita escolha diferente. A validação de destino ocorre antes do consumo. Não encontrei bypass nesse fluxo nos trechos revisados.
- **Escolha inválida pela rota:** ações inválidas e tipos incorretos são rejeitados antes de `resume_with_choice`; destino não oferecido é validado antes da consulta filha. A autenticação da rota é aplicada antes do despacho.
- **Vazamento de `ALFRED_TOKEN`, chaves de provedor ou HMAC:** não encontrei caminho concreto de exposição nos logs, respostas ou arquivos examinados. A chave não é incluída em `/healthz`; somente um booleano por provedor é devolvido. A bridge registra apenas tipo do erro interno e não persiste o segredo.
- **Autenticação de `/jobs` e `/v1/harness/*`:** com token, o despacho HTTP exige token; sem token, harness e histórico são limitados a loopback. `/jobs` GET também passa pela barreira global de token quando configurado. A exceção observada é `/healthz`, descrita acima.
- **Custo desconhecido virando zero:** não achei conversão geral de custo desconhecido para zero nas respostas ou no ledger. Respostas agregadas preservam `None` se alguma chamada não informa custo. O zero explícito para runtime local é intencional; consultas filhas sem custo informado herdam a estimativa configurada, que pode ser `None`.
- **Container, flags, mounts, usuário e timeout:** o sandbox usa rede `none` por padrão, limita recursos, descarta capabilities, aplica `no-new-privileges`, monta workspace somente leitura, evita root no container quando o host é root e encerra processos no timeout/cancelamento. Não identifiquei fuga concreta nos arquivos revisados.
- **`external_send=false`:** os destinos são filtrados no modo privado/offline e modelos cloud conhecidos são rejeitados como destinos locais sem envio externo. O achado do detector semântico acima é uma exceção relevante a esse controle.

## Casos de borda sugeridos

1. `POST /v1/harness/run` com `{"request_id":"r1","subtask":"A"}` e depois `{"request_id":"r1","subtask":"B"}`: rejeitar conflito de idempotência, sem devolver o resultado de A como se fosse B.
2. Dois `POST /v1/harness/run` simultâneos com o mesmo ID e corpo idêntico: executar uma vez e devolver o mesmo resultado a ambos.
3. Dois pedidos simultâneos com o mesmo ID e corpos diferentes: um vence; o outro recebe conflito explícito.
4. Mesmo ID, mesma tarefa e contexto, mas `conversation_id` diferente: definir e verificar a política de conflito; não compartilhar budget silenciosamente.
5. `POST /v1/harness/escolhas/<id>` com `{"action":"consult_other","selected_target":"inexistente"}`: erro de destino desconhecido, zero chamadas filhas, escolha ainda válida para uma decisão correta.
6. `POST /v1/harness/escolhas/<id>` com `{"action":"stop"}` repetido: resultado idempotente; zero chamadas filhas.
7. Decidir uma escolha com `consult_other` para destino válido e repetir exatamente a mesma decisão: devolver o resultado filho salvo; uma chamada filha total.
8. Após decisão válida, enviar outra ação ou outro destino para o mesmo `<id>`: conflito de escolha consumida; nenhuma chamada adicional.
9. Duas decisões concorrentes diferentes para o mesmo `<id>`: no máximo uma chamada filha; a perdedora recebe conflito.
10. Fazer `DELETE /jobs/<id>` e `GET /jobs/<id>` sem token com conexão remota, e com token incorreto: ambos devem ser recusados sem revelar conteúdo do job.
11. Em modo `offline`, configurar detector semântico para endpoint remoto, executar tarefa local e inspecionar tráfego: zero conexões externas.
12. Pré-criar `choices/`, `results/` e `budgets/` com modo `0755`, iniciar Alfred e verificar que os diretórios ficam `0700` antes de persistir/servir registros.
---

## Resposta do implementador

| Achado | Decisão | O que mudou | Teste |
|---|---|---|---|
| [MÉDIO] mesmo `request_id` com outro conteúdo recebe resultado antigo | **aceito** | impressão digital (subtask, contexto, conversa) gravada com o resultado; divergência = `idempotency_conflict` (409), não memorizada | `test_revisao_codex.py` casos 1, 3, 4; `teste_harness_http` 409 |
| [MÉDIO] classificador semântico remoto no modo offline | **aceito** (mais amplo) | `refusal_detector.model_id` remoto (`:cloud`) é configuração inválida em **qualquer** modo: o classificador recebe pergunta e resposta | caso 11 |
| [BAIXO] `/healthz` com metadados sem token | **aceito** | com `ALFRED_TOKEN` e sem token válido, `/healthz` responde só `ok`, `servico`, `versao` | `teste_chaves` |
| [BAIXO] subpastas de estado preexistentes com permissão larga | **aceito** | `chmod 0700` sempre em `choices/`, `results/`, `budgets/` | caso 12 |

Nenhum achado recusado.

Casos de borda: 1, 3, 4, 11 e 12 quebravam e viraram testes. Os casos 2, 5, 6, 7, 8 e 9 já estavam
cobertos por `teste_harness_http.py` e `test_resume_regressao.py`, e o caso 10 por `teste_chaves.py`
(GET/DELETE `/jobs` com token errado = 401). Observação sobre o caso 10: **sem** `ALFRED_TOKEN`, o
GET `/jobs/<id>` de tickets da ponte antiga continua aberto a quem alcança o endereço (comportamento
anterior, ids aleatórios de 64 bits). Tickets do harness exigem a regra do harness
(token ou 127.0.0.1). Isso está registrado como risco no relatório final.
