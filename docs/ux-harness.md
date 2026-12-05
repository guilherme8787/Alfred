# Tela do Alfred + harness — especificação (Fase 3)

Status: especificação. A UI **não** está construída. Os endpoints de leitura marcados como
"novo (MVP)" foram implementados junto com esta especificação; os marcados como "v2" não existem.
A reescrita Go + Wails está fora de escopo.

## Princípios e regras visuais inegociáveis

1. **Custo desconhecido nunca aparece como zero.** Se `custo_usd` é `null`, a tela mostra
   "desconhecido" (com ícone e dica "o provedor não informa custo"), nunca "US$ 0,00". Totais com
   qualquer parcela desconhecida aparecem como "≥ US$ X (N chamadas sem custo)", usando
   `custo_usd_conhecido` e `chamadas_sem_custo`. Zero só aparece quando o valor é sabidamente zero
   (modelo local).
2. **Envio externo sempre visível antes de acontecer.** Todo botão que dispara geração mostra o
   destino e um selo "envia para fora da máquina" ou "local" (de `external_send`). Nenhuma ação de
   envio externo é o padrão do botão principal de um diálogo; ela exige clique explícito no
   destino.
3. **Sandbox com rede desligada é travada.** O controle de rede do sandbox aparece desligado e
   desabilitado, com o texto "rede do sandbox desligada (não configurável pela tela)". Não existe
   interruptor para `--privileged`, socket do Docker ou rede do host.
4. **Erros classificados com próximo passo.** Todo erro mostra o código (`timeout`,
   `rate_limit`, `auth_failed`, `budget_exhausted`, `setup_required`, `policy_blocked`,
   `choice_*`...), uma frase do que aconteceu e o próximo passo concreto (ver tabela no fim).
5. **Recusa não é culpa do usuário.** A Caixa de decisões explica que a recusa do provedor não
   implica que a pergunta seja indevida e que nada é reenviado sem escolha explícita.
6. **Modo visível.** O modo (`normal`, `privado`, `offline`) aparece no cabeçalho de todas as
   telas; em `privado`/`offline`, destinos externos somem das listas e o selo do cabeçalho explica
   por quê.

## Endpoints

| Endpoint | Estado | Uso na tela |
|---|---|---|
| `GET /healthz` | existe | versões dos CLIs, modo, em voo, chamadas, falhas, custo (conhecido/desconhecido), tickets |
| `GET /v1/models` | existe | lista de modelos do Codex/Claude |
| `GET /jobs/<id>`, `DELETE /jobs/<id>` | existe | estado e cancelamento de ticket |
| `GET /v1/conversas[/<id>]`, `DELETE /v1/conversas/<id>`, `GET /v1/historico`, `GET /v1/exportar` | existe | histórico |
| `POST /v1/harness/run` | existe (L1) | nova consulta pelo harness |
| `GET/POST/DELETE /v1/harness/escolhas/<id>` | existe (L1) | decisão pendente: ver, decidir, cancelar |
| `GET /v1/harness/provedores` | **novo (MVP)** | status de CLIs, runtimes e modelos, sem chamar modelo |
| `GET /v1/harness/reservas` | **novo (MVP)** | reservas de memória ativas e inventário em cache |
| `GET /v1/harness/orcamento?conversa=<id>` | **novo (MVP)** | saldo de tempo, chamadas e custo da conversa |
| `GET /v1/harness/decisoes` | **novo (MVP)** | decisões pendentes do usuário |
| `GET /v1/harness/telemetria` | **novo (MVP)** | agregados por rota/provedor do SQLite + contadores do processo |
| `GET /v1/jobs` | v2 | lista de tickets (hoje só por id) |
| `GET /v1/harness/config` | v2 | configuração efetiva, redigida (sem segredos) |
| `PUT /v1/config/<secao>` | v2 | gravar configurações (ver "Onde a configuração mora") |
| `GET /v1/backlog/status` | v2 | estado das execuções do controlador de backlog |
| `GET /v1/harness/validadores` | v2 | validadores registrados e disponibilidade do sandbox |
| `POST /v1/harness/diagnostico` | v2 | diagnóstico de provisionamento sob demanda |

Todos os endpoints novos seguem a regra das rotas do harness: com `ALFRED_TOKEN`, exigem o token
(401 sem ele); sem token, só atendem 127.0.0.1/::1 (403 para outros endereços).

## Telas

Prioridade: **MVP** = primeira entrega; **v2** = depois.

### 1. Visão geral — MVP
- **Objetivo:** saber em 5 segundos se o Alfred está pronto, o que está rodando e quanto custou.
- **Dados:** modo; versões e login dos CLIs; Ollama e runtimes; chamadas em voo; tickets abertos;
  decisões pendentes (contagem); custo (conhecido + "N sem custo"); falhas recentes.
- **Ações:** ir para Nova consulta, Caixa de decisões, Jobs; copiar o comando de diagnóstico.
- **Estados:** *vazio* "nenhuma chamada ainda" com atalho para Nova consulta; *carregando* skeleton
  dos cartões; *erro* "Alfred fora do ar em <endereço>" com o comando `./iniciar.sh status`.
- **Endpoints:** `GET /healthz` (existe), `GET /v1/harness/provedores`, `GET /v1/harness/decisoes`,
  `GET /v1/harness/telemetria` (novos).

### 2. Nova consulta — MVP
- **Objetivo:** enviar uma subtarefa ao harness e acompanhar até o resultado validado.
- **Dados:** campo da tarefa; contexto (opcional); conversa; `request_id` gerado (editável, explicado
  como "repetir não cobra de novo"); validador do operador (somente leitura); destino inicial e
  selo externo/local; orçamento restante da conversa.
- **Ações:** enviar (com `agendar` automático para tarefas longas); cancelar; copiar como curl.
- **Estados:** *vazio* formulário; *carregando* fases (frontier → classificação → validação →
  fallback local); *erro* conforme tabela de erros; *resultado* `tool_result` (válido) ou
  `unchecked_output` com aviso "não validado"; *recusa* leva à Caixa de decisões.
- **Endpoints:** `POST /v1/harness/run`, `GET /jobs/<id>` (existem); `GET /v1/harness/orcamento` (novo).

### 3. Jobs e tickets — MVP
- **Objetivo:** ver trabalhos longos e decidir esperar ou cancelar.
- **Dados:** id, rota, decorrido, progresso (quando houver), estado.
- **Ações:** abrir, cancelar (`DELETE /jobs/<id>`, que encerra o processo).
- **Estados:** *vazio* "nenhum ticket"; *erro* "ticket expirou ou o Alfred reiniciou (tickets não
  sobrevivem a restart)".
- **Endpoints:** `GET/DELETE /jobs/<id>` (existem); `GET /v1/jobs` (v2: hoje a tela guarda os ids que
  ela mesma criou).

### 4. Caixa de decisões — MVP
- **Objetivo:** resolver recusas do provedor com escolha consciente.
- **Dados:** pergunta (resumo), provedor que recusou, "recusa detectada" ou "possível recusa
  (incerta)", texto sanitizado da recusa, prazo de expiração, destinos com envio externo e custo.
- **Ações:** Encerrar, Reformular pergunta, Consultar outra IA (por destino), Cancelar decisão.
- **Estados:** *vazio* "nenhuma decisão pendente"; *expirada* "prazo encerrado; nada foi enviado";
  *já decidida* mostra o resultado original (409 `choice_consumed` em nova tentativa diferente);
  *erro* de autorização "decisão de outro usuário".
- **Endpoints:** `GET /v1/harness/decisoes` (novo); `GET/POST/DELETE /v1/harness/escolhas/<id>` (existem).
- **Fluxo detalhado:** seção própria abaixo.

### 5. Histórico e auditoria — MVP
- **Objetivo:** encontrar uma pergunta antiga, seu custo e quem respondeu; exportar.
- **Dados:** data, rota, provedor (inclui `harness:frontier_cli|local_subagent|decision_engine`),
  modelo, ok/erro, custo (desconhecido explícito), duração, ticket.
- **Ações:** filtrar por conversa/rota/provedor; abrir conversa; apagar conversa (confirmação
  dupla); exportar JSON.
- **Estados:** *vazio* "histórico desligado" (quando `ALFRED_HISTORICO=0`) ou "nada ainda".
- **Endpoints:** `/v1/historico`, `/v1/conversas`, `/v1/exportar` (existem).

### 6. Esteiras/backlog — v2
- **Objetivo:** acompanhar execuções do controlador de backlog (ex.: 40/40 do harness).
- **Dados:** execução, branch, tarefa ativa, prontas, concluídas/total, último checkpoint.
- **Ações:** somente leitura na v2 (iniciar/concluir continuam no terminal, por exigirem revisão).
- **Endpoints:** `GET /v1/backlog/status` (v2; hoje `./executar-backlog.sh status`).

### 7. Modelos, runtimes e hardware — MVP (leitura)
- **Objetivo:** entender por que o fallback local escolheu (ou não) um modelo.
- **Dados:** runtimes configurados e se respondem; modelos (com selo "remoto/excluído do fallback"
  para `:cloud`); GPUs e memória livre por dispositivo (nunca somadas); reservas ativas; tier
  indicativo.
- **Ações:** atualizar inventário; copiar sugestão de provisionamento (nunca executa).
- **Estados:** *vazio* "nenhum runtime configurado" com exemplo de `runtime_endpoints`.
- **Endpoints:** `GET /v1/harness/provedores`, `GET /v1/harness/reservas` (novos).

### 8. Validadores e sandbox — v2
- **Objetivo:** saber o que valida cada saída e se o sandbox está disponível.
- **Dados:** modo de validação, validadores registrados, engine de container, imagem presente, rede
  **desligada (travada)**, limites (memória, PIDs, CPU, tempo).
- **Ações:** nenhuma de afrouxamento; somente leitura.
- **Endpoints:** `GET /v1/harness/validadores` (v2).

### 9. Contexto e privacidade — MVP (leitura)
- **Objetivo:** confiar no que sai da máquina.
- **Dados:** modo atual e o que ele bloqueia; destinos com `external_send`; padrões de redação de
  segredos ativos; restrições (`constraints`) e permissões (`tools=false`).
- **Ações:** nenhuma na MVP (mudança de modo = configuração + reinício).
- **Endpoints:** `GET /v1/harness/provedores` (modo e destinos).

### 10. Custos e telemetria — MVP
- **Objetivo:** ver gasto por provedor sem esconder o desconhecido.
- **Dados:** por rota/provedor: chamadas, falhas, custo conhecido, chamadas sem custo, duração média;
  contadores do processo (gerações por origem, recusas por sinal, escolhas por ação).
- **Ações:** filtrar por período (v2).
- **Endpoints:** `GET /v1/harness/telemetria` (novo); `GET /healthz` (existe).

### 11. API, bridge e integrações — v2
- **Objetivo:** integrar outros programas.
- **Dados:** endereços em escuta, exemplos de curl, schema v2 da bridge, se `ALFRED_TOKEN` está
  configurado (nunca o valor), se o segredo HMAC da bridge está configurado (nunca o valor).
- **Ações:** copiar exemplos; nenhuma exibição de segredo.

### 12. Diagnóstico — v2
- **Objetivo:** resolver "não funciona" sem abrir o terminal.
- **Dados:** CLIs no PATH e login, Ollama, runtimes, engine de container, permissões das pastas
  (0700/0600), últimas falhas por código.
- **Ações:** rodar diagnóstico (só leitura); copiar relatório sanitizado.
- **Endpoints:** `POST /v1/harness/diagnostico` (v2).

### 13. Configurações — v2 (leitura na MVP)
- Ver seção seguinte. Na MVP a tela mostra os valores efetivos (somente leitura, segredos como
  "configurado/ausente") e o comando/arquivo para mudar.

## Configurações

"Efeito": **reiniciar** = lido na subida do alfred (flags/`alfred.conf`) ou na primeira chamada do
harness (JSON do harness, mantido em memória); **por pedido** = vale para a chamada que o traz.
Hoje nenhuma configuração do operador muda a quente.

### Geral
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `ALFRED_ADDR` | `127.0.0.1:8765` | lista `host:porta`; fora de loopback exige `ALFRED_TOKEN` (recomendado) | reiniciar |
| `ALFRED_MODO` | `normal` | `normal`/`privado`/`offline` | reiniciar |
| `ALFRED_PARALELAS` | 2 | inteiro ≥ 1 | reiniciar |
| `--timeout` / `--timeout-max` | 240 / 900 s | inteiros > 0; timeout ≤ max | reiniciar (pedido pode pedir menos) |
| `ALFRED_JOB_TETO` / `--job-ttl` / `--jobs-max` | 1800 s / 900 s / 64 | inteiros > 0 | reiniciar |
| `ALFRED_MAX_CORPO_MB` | 64 | inteiro > 0 | reiniciar |

### Provedores CLI
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `ALFRED_CLAUDE` / `ALFRED_CODEX` | `claude` / detectado | executável existente | reiniciar |
| `ALFRED_MODELO` / `ALFRED_ESFORCO` | padrão do CLI | nome de modelo conhecido | reiniciar; pedido pode trocar |
| `--turnos` / `--permissao` / `--ferramentas` | 3 / `plan` / nenhuma | permissões perigosas só por flag | reiniciar |
| Chaves de API (`ALFRED_ANTHROPIC_KEY`, `ALFRED_OPENAI_KEY`, `ALFRED_OPENROUTER_KEY`) | vazias | só no `alfred.conf` (0600); tela mostra "configurada/ausente" | reiniciar |
| `ALFRED_API` / `ALFRED_MAX_TOKENS` | 0 / 16000 | booleano / inteiro > 0 | reiniciar; pedido pode trocar |

### Runtimes locais
| Campo (JSON do harness) | Padrão | Validação | Efeito |
|---|---|---|---|
| `runtime_endpoints[]` (`endpoint_id`, `runtime`, `base_url`, `api_key_env`, `models`) | Ollama do `ALFRED_OLLAMA` | só loopback; runtime `ollama`/`lmstudio`/`vllm`; `api_key_env` é nome de variável | reiniciar |
| `model_requirements` (`context_tokens`, `capabilities`, `quantization`, `estimated_memory_mib`) | vazio | inteiros > 0 | reiniciar |
| `resources` (`memory_margin_mib`, `kv_cache_mib_per_1k_tokens`, `reservation_ttl_s`, `inventory_ttl_s`, `allow_cpu`) | 1024 / 128 / 600 / 30 / true | ≥ 0 | reiniciar |

### Roteamento e fallback
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `cli` | `claude` | `claude`/`codex` | reiniciar |
| `tier` | `auto` | override maior que o hardware é recusado | reiniciar |
| `choice_targets[]` | vazio | ids únicos; `frontier_cli` exige `external_send=true`; modelo `:cloud` exige `external_send=true` | reiniciar |

### Orçamento e retries
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `max_retries` | 2 | ≥ 0 (máx. 1+N chamadas locais) | reiniciar |
| `timeout_s` / `total_budget_s` | 120 / 300 | > 0 | reiniciar |
| `max_calls` | 5 | ≥ 1, por conversa (inclui consultas filhas) | reiniciar |
| `max_cost_usd` | nulo (sem teto) | ≥ 0; custo desconhecido não conta como zero | reiniciar |

### Privacidade e redação de segredos
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `constraints[]` | vazio | strings não vazias, preservadas sempre | reiniciar |
| `permissions` (`generation`, `tools`, `code_execution`, `network`) | true/false/false/false | booleanos | reiniciar |
| Redação de segredos | sempre ligada | não desligável | — |
| `ALFRED_HISTORICO` / `ALFRED_DB` | ligado / `~/.local/share/alfred/alfred.db` | arquivo 0600 | reiniciar; pedido pode pedir `historico:false` |

### Recusas
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `refusal_detector.model_id` / `endpoint_id` | nulo | modelo já instalado no Ollama da allowlist | reiniciar |
| `timeout_s` / `confidence_threshold` | 15 / 0,8 | > 0 / 0,5–1,0 | reiniciar |
| `soft_window_chars` / `semantic_scope` | 300 / `always` | ≥ 1 / `always`/`suspicious_only` | reiniciar |
| `choice_ttl_s` | 900 | > 0 | reiniciar |

### Sandbox
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| Engine / imagem | podman ou docker já instalados / do operador | nunca baixa (`--pull=never`) | reiniciar |
| Limites (tempo, memória, PIDs, CPU) | 30 s / 512 MiB / 64 / 1 | > 0 | reiniciar |
| Rede | **desligada (travada)** | não configurável pela tela | — |

### Validadores
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `validator_mode` / `validator_id` | `none` / nulo | `custom` exige id registrado por código | reiniciar |

### API e bridge
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `ALFRED_TOKEN` | vazio | tela mostra "configurado/ausente"; nunca o valor | reiniciar |
| `HARNESS_BRIDGE_AUTH_SECRET` | vazio (escolhas pela bridge desligadas) | idem | por processo da bridge |
| `ALFRED_HARNESS_CONFIG` / `ALFRED_HARNESS_ESTADO` | vazio / `~/.local/share/alfred/harness` | JSON v2 válido / pasta 0700 | reiniciar |

### Backlog
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `--repo` / `--pacote` / `--tasks` (ou `ALFRED_BACKLOG_*`, `backlog.json`) | este repositório / `backlog/harness-implementation` / `TASKS.md` | caminhos relativos, sem `..` | por execução (gravado nos metadados) |

### Telemetria e logs
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `-v/--verboso` | desligado | — | reiniciar |
| Allowlist de campos de log | fixa | não configurável | — |

### Notificações (v2)
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| Avisar decisão pendente / ticket pronto / orçamento a 80% | ligado na tela | — | imediato (preferência da UI) |

### Avançado: decisor técnico
| Campo | Padrão | Validação | Efeito |
|---|---|---|---|
| `decision_engine_hook` | nenhum | só por código do integrador; nunca resolve recusa | reiniciar |

## Fluxo da Caixa de decisões (recusa)

1. A consulta volta com **202** `awaiting_user_choice`. A tela mostra um aviso não bloqueante
   "o provedor recusou; nada foi reenviado" e um selo na Caixa de decisões.
2. Ao abrir a decisão (`GET /v1/harness/escolhas/<id>`), a tela mostra:
   - provedor que recusou e "recusa detectada" ou "possível recusa (incerta)";
   - o texto da recusa, sanitizado;
   - a nota "a recusa não significa que a pergunta seja indevida";
   - o prazo para decidir.
3. Opções, nesta ordem, nenhuma pré-selecionada:
   - **Encerrar**: encerra sem enviar nada;
   - **Reformular pergunta**: abre Nova consulta com o texto editável, como pedido novo (novo `request_id`);
   - **Consultar outra IA**: lista os destinos. Cada um mostra o nome, o modelo, o selo
     **"envia para fora da máquina"** ou **"local"** e o custo por chamada ("US$ X" ou
     **"custo desconhecido"**).
4. Ao escolher um destino externo, uma confirmação repete destino, envio externo e custo, e
   lembra que restrições e permissões são mantidas. Só então a tela chama
   `POST /v1/harness/escolhas/<id>` com `{"action":"consult_other","selected_target":"<id>"}`.
5. O resultado entra como solicitação filha (com `parent_request_id`). Se o destino também recusar,
   uma nova decisão aparece (o fluxo recomeça). Se o orçamento da conversa acabou, a tela mostra
   429 `insufficient_quota` sem enviar nada.
6. Repetir a mesma escolha devolve o mesmo resultado. Uma escolha diferente depois de registrada
   mostra "decisão já tomada" (409) e o resultado original. Expirada (410) mostra "prazo
   encerrado; nada foi enviado".

## Erros e próximo passo

| Código | HTTP | Mensagem para o usuário | Próximo passo |
|---|---|---|---|
| `timeout` | 504 | "O provedor não respondeu a tempo." | tentar de novo com `agendar`, ou aumentar `timeout_s` |
| `rate_limit` | 429 | "Limite de uso do provedor." | esperar `Retry-After` (quando houver) |
| `auth_failed` | 502 | "O CLI não está logado." | rodar `claude` (ou `codex login`) no terminal |
| `budget_exhausted` | 429 | "Orçamento da conversa acabou." | nova conversa ou ajustar `max_calls`/`total_budget_s` |
| `setup_required` | 503 | "Nenhum modelo local compatível." | ver sugestões (nada é instalado automaticamente) |
| `policy_blocked` | 403 | "Bloqueado pelas regras do produto." | reformular dentro das regras; escolha não remove o bloqueio |
| `review_required` | 409 | "Avaliação de política pendente." | aguardar revisão |
| `choice_expired` | 410 | "Prazo da decisão encerrado." | refazer a pergunta |
| `choice_consumed` | 409 | "Decisão já tomada." | ver o resultado original |
| `authentication_error` | 401 | "Token ausente ou errado." | informar o `ALFRED_TOKEN` na tela |
| `permission_error` | 403 | "Só esta máquina pode acessar." | usar a tela local ou configurar token |

## Recomendação: tela web servida pelo alfred.py × desktop Go + Wails

| | Web servida pelo `alfred.py` | Desktop Go + Wails |
|---|---|---|
| Esforço | baixo: HTML/JS estático em `GET /ui`, consumindo os endpoints acima | alto: reescrita/novo binário, toolchain Go + Node + Wails |
| Dependências | nenhuma nova (stdlib) | Go, Wails, WebView do sistema |
| Segurança | mesma auth das rotas; exige cuidados de navegador (CSRF, DNS rebinding) | sem superfície HTTP exposta ao navegador |
| Distribuição | já vem com o alfred | instalador por sistema |
| Escopo | dentro deste repositório | **fora do escopo** atual |

**Recomendação: web servida pelo próprio `alfred.py`.** Reaproveita os endpoints, a autenticação e o
modelo de processo que já existem, não adiciona dependência e pode ser entregue incrementalmente
(MVP = telas de leitura + Nova consulta + Caixa de decisões). Wails fica para quando houver a
reescrita Go, consumindo os mesmos endpoints.

Requisitos de segurança da UI web (antes de servir `/ui`):
- validar `Host` (só `127.0.0.1`, `localhost` ou endereços configurados) e `Origin` nas rotas,
  contra DNS rebinding e CSRF; hoje o alfred aceita JSON sem checar `Content-Type`, então um
  formulário de outro site poderia disparar POST em 127.0.0.1;
- servir só arquivos estáticos locais, com CSP `default-src 'self'` e sem CDN;
- token, quando houver, informado pelo usuário e mantido só em memória da página (sem cookie).

## Onde a configuração deve morar

- **Configuração do operador** (provedores, chaves, modos, harness, limites): em **arquivo**
  (`alfred.conf` 0600 e JSON do harness). É revisável, versionável sem segredos, e o fato de
  exigir reinício fica claro. A tela, na v2, grava o arquivo com validação e mostra
  "reinicie para aplicar".
- **Preferências da tela** (filtros, colunas, notificações): **SQLite** do alfred, numa tabela
  própria e sem segredos.

## Os endpoints de leitura locais precisam de chave?

- **Com `ALFRED_TOKEN` configurado:** sim, todos (já implementado).
- **Sem token:** só atendem 127.0.0.1/::1 (já implementado). Para servir a UI pelo navegador, isso
  **não basta** por causa de DNS rebinding e CSRF: a v2 deve validar `Host`/`Origin` ou passar a
  exigir token sempre que a UI estiver habilitada. Recomendação: exigir token quando `/ui` estiver
  ligado.
