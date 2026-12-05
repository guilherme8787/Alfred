# UX Blueprint — Alfred + harness (Fase UX, antes da Fase E)

**Status: aprovado com os ajustes A1–A5 (seção 0), que prevalecem sobre o restante.** Este documento detalha
`docs/ux-harness.md` (especificação anterior) e foi conferido contra o código do `main` em
`0bd4917`. Onde a tela pede algo que o backend não expõe, aparece um **gap `Gnn`** (seção 2).

Legenda de endpoints: ✅ existe · 🟡 existe parcialmente · ❌ falta (com o gap).

---

## 0. Ajustes de execução (prevalecem sobre as seções seguintes)

- **A1 — Electron, nada de navegador.** A interface é só o app Electron (renderer React + Vite +
  TypeScript, CSS próprio). O `alfred.py` não serve UI (`/ui` e G16 deixam de existir). O processo
  principal sobe o alfred como sidecar em 127.0.0.1 com porta efêmera, gera o `ALFRED_TOKEN`, guarda
  com `safeStorage` e **nunca** o entrega ao renderer: toda chamada passa por proxy IPC com
  allowlist de rotas. Não há campo de token na tela; onde o texto fala em "campo de token" ou
  "401 pede token", leia "o app reinicia o sidecar e mostra erro de conexão".
  `contextIsolation`, `sandbox`, CSP estrita, nenhum conteúdo remoto, instância única. Fechar
  minimiza para a bandeja mantendo jobs; "Sair" encerra tudo e avisa se houver job ativo. Iniciar
  com o sistema: desligado por padrão.
- **A2 — Escopo completo.** Não há "v2": todas as telas e todos os gaps entram, mais perfis de
  configuração, backup e restauração do SQLite, comparação de execuções no Histórico e atalhos de
  teclado.
- **A3 — Gaps novos.**
  - G25: orçamento diário global, com alertas em 80% e 100%, e aumento de teto pela Caixa de
    decisões, com auditoria.
  - G26: política de execução do sandbox (manual, automática, automática só com testes verdes),
    com isolamento sempre travado.
  - G27: troca de modo pela tela, reiniciando o sidecar e avisando se houver job ativo.
  - G28: controle de esteiras: iniciar, pausar, retomar e concluir, este só com checagens verdes e
    revisão humana.
- **A4 — SSE obrigatório** (G14): alimenta bandeja e notificações (decisão nova, ticket pronto,
  orçamento em 80%/100%, sidecar reiniciado).
- **A5 — Políticas.**
  - Fallback local automático dentro do orçamento; aprovação quando muda o destino externo ou o
    custo.
  - Decisões pendentes nunca expiram.
  - Histórico completo visível localmente.
  - Orçamento diário e por conversa pedidos no onboarding; pular = sem teto, com aviso permanente.
  - Token obrigatório sempre e rotas antigas mantidas com token.
  - Hardening: `Host`, `Origin`, `Content-Type`, bind loopback e `/healthz` mínimo sem token
    (G15).
  - A bridge usa por padrão o mesmo diretório de estado do alfred (G24).
  - Dados no `userData` de cada instalação, sem contas e sem servidor.

---

## 1. Inventário de features (o que o backend faz hoje)

| ID | Feature | Onde está | Exposição HTTP |
|---|---|---|---|
| F01 | Consulta pelo harness (frontier → classificação → validação) | `harness/orchestration/harness.py` | ✅ `POST /v1/harness/run` |
| F02 | Idempotência por `request_id` + conflito de conteúdo | `retry.py`, `integration/store.py` | ✅ 200 replay / 409 `idempotency_conflict` |
| F03 | Ticket para trabalho longo (`agendar`) | `alfred.py` `Trabalho` | ✅ 202 + `GET/DELETE /jobs/<id>` |
| F04 | Fallback local só por falha técnica recuperável | `harness.py` `_local_path` | 🟡 visível só no resultado final (`source`, `errors`) |
| F05 | Seleção de modelo por memória e reserva atômica | `models/resolver.py` | ✅ `GET /v1/harness/reservas` (leitura) |
| F06 | Validação (json/python/bash/schema/funcional) + **reparo local** | `validators/*`, `harness.py` | 🟡 só `validation_errors` agregados |
| F07 | Decisor técnico (hook do integrador, no máximo 1 chamada) | `decision_engine.py` | 🟡 só `decision_attempts` no resultado |
| F08 | Detecção de recusa (estruturada / heurística / semântica) | `frontier/failures.py` | ✅ `refusal_assessment` no resultado |
| F09 | Escolha explícita (encerrar / reformular / outra IA) + consulta filha | `harness.py` `resume_with_choice` | ✅ `/v1/harness/escolhas/<id>`, `GET /v1/harness/decisoes` |
| F10 | Orçamento por conversa (chamadas, tempo, custo) | `integration/store.py` | ✅ `GET /v1/harness/orcamento?conversa=` |
| F11 | Custo conhecido × desconhecido | ponte + harness | ✅ `custo_usd`/`custo_usd_conhecido`/`chamadas_sem_custo` |
| F12 | Modos normal / privado / offline | `alfred_harness.py` | 🟡 lido em `/healthz` e `provedores`; troca só reiniciando |
| F13 | Minimização, redação de segredos, constraints, permissões | `execution/minimize.py`, `config.py` | ❌ não exposto (G07) |
| F14 | Sandbox de container (rede desligada, sem privilégio) | `execution/isolation.py` | ❌ status não exposto (G09) |
| F15 | Histórico SQLite, conversas, exportação | `alfred.py` `Memoria` | 🟡 filtros só `limite` e `conversa` (G12) |
| F16 | Telemetria agregada | `alfred.py` `agregado()`, `telemetry/metrics.py` | 🟡 sem recorte por período (G13) |
| F17 | Acesso: `ALFRED_TOKEN` ou só 127.0.0.1 | `alfred.py` | ✅ 401/403 |
| F18 | Bridge JSON com HMAC | `integration/bridge.py` | — (processo à parte) |
| F19 | Controlador de backlog/esteiras (inclusive outros repos) | `tools/alfred_backlog.py` | ❌ só CLI (G10) |
| F20 | Inventário de hardware e tier indicativo | `hardware/*`, `models/tiers.py` | 🟡 dispositivos sim, tier não (G23) |
| F21 | Diagnóstico de provisionamento (sugestões, nunca executa) | `runtimes/provisioning.py` | 🟡 só dentro de erro 503 `sugestoes` (G11) |
| F22 | Ponte legada (`/v1/chat/completions`, `/run`) com progresso | `alfred.py` | ✅ (fora do harness) |
| F23 | Chaves de API de provedor (status) | `alfred.py` 1.3 | ✅ `chaves_api` booleano em `/healthz` (com token) |
| F24 | **Presets de execução** | — | ❌ **não existe** (G01) |

### Como o "loop de reparo do validador" funciona de verdade (F06)

A tela precisa contar exatamente isto, sem prometer mais:

1. O frontier gera o artefato e o validador do operador reprova. O frontier **não** é chamado de
   novo.
2. Como `invalid_artifact` é falha técnica recuperável, o harness vai para o modelo local. A
   primeira chamada local recebe `previous_error`, a mensagem do validador, como feedback.
3. Se o local também reprovar, há nova tentativa só se o erro **mudou** (mudança material) e ainda
   houver `max_retries` e orçamento. O mesmo erro duas vezes encerra o laço.
4. Esgotado o laço, o decisor técnico (se o integrador configurou um) é chamado no máximo uma vez,
   com o mesmo validador.
5. Sem modelo local compatível, o resultado é `setup_required`, mesmo que o problema original tenha
   sido validação.

Hoje a resposta traz só o agregado (`attempts`, `local_attempts`, `validation_errors`, `errors`). A
linha do tempo por tentativa é o gap **G03**.

---

## 2. Gaps de backend (o blueprint pede, o backend não expõe)

| Gap | O que falta | Telas afetadas | Proposta mínima | Bloqueia MVP? |
|---|---|---|---|---|
| G01 | **Presets de execução** (todos os gaps G01–G28 entram no escopo; a coluna "Bloqueia MVP?" é histórica): o pedido não escolhe validador, timeout, retries, destinos nem modo. Tudo vem de uma única configuração do operador. | Nova consulta, Configurações | `perfis` nomeados no JSON do harness, definidos pelo operador; `"perfil": "<nome>"` no pedido, validado no servidor e incluído na impressão digital de idempotência; `GET /v1/harness/perfis`. O pedido continua sem poder **afrouxar** (sem tools, sem rede, constraints só somam). | **sim** para o fluxo com presets |
| G02 | Fases em tempo real do harness (frontier, classificação, validação, fallback, reparo) | Nova consulta, Jobs, Shell | `fase` e `tentativas` no corpo do ticket (`GET /jobs/<id>`); depois SSE | não (há `executando` genérico) |
| G03 | Linha do tempo por tentativa (fonte, modelo, erro de validação de cada uma) | Nova consulta, Histórico | campo `tentativas[]` no `HarnessResult` (schema v2 compatível, opcional) | não |
| G04 | Cancelar execução **síncrona** do harness | Nova consulta | a tela sempre envia `agendar: true` e cancela por `DELETE /jobs/<id>` (já funciona); ou `DELETE /v1/harness/run/<request_id>` | não (contornável) |
| G05 | Listar tickets | Jobs, Shell | `GET /v1/jobs` (tickets em memória, com rota e estado) | **sim** para Jobs após recarregar a página |
| G06 | Login dos CLIs (não só a versão) | Onboarding, Diagnóstico, Visão geral | `login: true/false/desconhecido` em `provedores`, via `claude auth status` / `codex login status` (sem chamar modelo), com cache | sim para Onboarding |
| G07 | Configuração efetiva redigida (validador, limites, constraints, permissões, redação) | Contexto/privacidade, Configurações, Validadores | `GET /v1/harness/config`, sem segredos | sim para Contexto/privacidade |
| G08 | Gravar configuração e recarregar | Configurações, Onboarding | `PUT /v1/config/<secao>` validado + "reinicie para aplicar" | não (MVP somente leitura) |
| G09 | Status de validadores e sandbox (engine, imagem, limites, rede travada) | Validadores/sandbox, Diagnóstico | `GET /v1/harness/validadores` | não |
| G10 | Status das esteiras do backlog | Esteiras | `GET /v1/backlog/status` (o mesmo JSON de `executar-backlog.sh status`) | não |
| G11 | Diagnóstico sob demanda | Diagnóstico, Onboarding | `POST /v1/harness/diagnostico` (somente leitura, usa `provisioning.diagnose`) | não |
| G12 | Filtros do histórico (rota, provedor, status, período) e paginação | Histórico, Custos | `?rota=&provedor=&ok=&desde=&ate=&antes_de=` em `/v1/historico` | não |
| G13 | Telemetria por período | Custos/telemetria | `?desde=&ate=` em `/v1/harness/telemetria` | não |
| G14 | Notificações sem polling | Shell | SSE `GET /v1/eventos` (decisão nova, ticket pronto, orçamento a 80%) | não (polling serve) |
| G15 | Defesa do navegador (CSRF / DNS rebinding) | todas | checar `Host`/`Origin`, exigir `Content-Type: application/json` nos POST/PUT, token obrigatório | **sim** |
| G16 | ~~Servir a UI estática~~ | — | **removido (A1)**: a UI é o Electron; o alfred não serve UI | — |
| G17 | Reabrir um resultado do harness por `request_id` | Histórico, Jobs, Decisões | `GET /v1/harness/run/<request_id>` (lê o store de idempotência) | **sim** para ligar histórico ↔ resultado |
| G18 | Texto da pergunta na decisão (para "Reformular") | Caixa de decisões | campo `pergunta` em `GET /v1/harness/escolhas/<id>` (só para o dono) | sim para Reformular com texto preenchido |
| G19 | Checklist de primeiro uso | Onboarding | dá para montar com `healthz` + `provedores` + G06; nada novo além de G06 | — |
| G20 | Listar conversas com orçamento | Custos, Nova consulta | `GET /v1/harness/orcamento` sem `conversa` = lista das conversas com saldo | não |
| G21 | Saber se há decisor técnico configurado | Validadores, Configurações | `decisor_configurado: bool` em G07 | não |
| G22 | Trocar modo sem reiniciar | Shell, Contexto/privacidade | fora do MVP: troca exige reinício (documentar na tela) | não |
| G23 | Tier indicativo e motivo da escolha do modelo | Modelos/hardware | `tier` e `rejeicoes` (`last_rejections` do seletor) em `reservas` | não |
| G24 | Origem da decisão na bridge × no alfred | Caixa de decisões, API/bridge | a bridge usa por padrão o mesmo diretório de `ALFRED_HARNESS_ESTADO` | sim |
| G25 | Orçamento diário global + alertas 80/100% + aumento de teto auditado | Shell, Onboarding, Custos, Decisões | ledger diário no estado do harness; `GET/PUT /v1/harness/orcamento-diario`; eventos SSE | sim |
| G26 | Política de execução do sandbox (manual / automática / só com testes verdes) | Validadores/sandbox, Configurações | `sandbox_policy` na configuração; validação funcional consulta a política | sim |
| G27 | Troca de modo pela tela | Shell, Contexto/privacidade, Configurações | `PUT /v1/config` grava; o Electron reinicia o sidecar avisando de jobs ativos | sim |
| G28 | Controle de esteiras | Esteiras | `POST /v1/backlog/{iniciar,pausar,retomar,concluir}`; concluir só com checagens verdes e confirmação humana | sim |

---

## 3. Telas

Cada tela traz: objetivo; features combinadas; fluxos concretos; ações e decisões; estados;
endpoints; configurações que a afetam.

### 3.1 Shell (moldura de todas as telas) — MVP
- **Objetivo:** saber, em qualquer tela, onde estou, se o Alfred está de pé, em que modo, e se há
  algo pedindo minha atenção.
- **Features:** F12 (modo), F17 (acesso), F09 (decisões pendentes), F03 (tickets), F10/F11
  (orçamento da conversa atual), F23 (chaves configuradas).
- **Elementos:** cabeçalho com modo (selo `normal`/`privado`/`offline` e explicação ao passar o
  mouse); indicador de conexão; contagem de decisões pendentes (link para a Caixa); tickets em
  andamento; orçamento da conversa ativa ("2/5 chamadas · ≥ US$ 0,02 · 1 sem custo"); campo de
  token (só quando o servidor responde 401); navegação lateral pelas 13 telas.
- **Fluxo:** o usuário está em Histórico, chega uma recusa de uma consulta agendada, o selo de
  decisões vira 1, ele clica e vai direto à decisão. O orçamento no cabeçalho mostra que sobra
  1 chamada, e ele já sabe que só pode consultar mais uma IA.
- **Ações:** trocar de tela; informar ou limpar o token (mantido só na memória da página); abrir a
  decisão mais antiga.
- **Estados:** *carregando*: esqueleto do cabeçalho. *Erro*: "Alfred fora do ar em
  127.0.0.1:8765", com o comando `./iniciar.sh status`. *401*: campo de token em destaque.
  *Degradado*: `/healthz` responde mínimo (sem token); o cabeçalho mostra só versão e pede token
  para o resto.
- **Endpoints:** ✅ `/healthz`, ✅ `/v1/harness/decisoes`, ✅ `/v1/harness/orcamento`, ❌ `GET /v1/jobs`
  (G05), ❌ SSE (G14, MVP usa polling de 10 s), ❌ `/ui` (G16), ❌ defesa do navegador (G15).
- **Configurações:** `ALFRED_MODO`, `ALFRED_TOKEN`, `ALFRED_ADDR`.

### 3.2 Onboarding (primeiro uso) — MVP
- **Objetivo:** sair do zero até a primeira consulta validada sabendo o que vai sair da máquina.
- **Features:** F23, F12, F05/F20, F21, F17, F01.
- **Passos:**
  1. Detectar: CLIs (versão e login), Ollama e modelos, GPU e memória.
  2. Escolher modo: normal, privado ou offline, com explicação do que cada um bloqueia.
  3. Revisar destinos de "Consultar outra IA" (envio externo e custo).
  4. Fazer uma consulta de teste benigna.
- **Fluxo combinado:** Claude logado, Codex sem login, Ollama com dois modelos (um deles
  `:cloud`). O checklist mostra o Codex com "faça `codex login`", o `:cloud` com o selo "remoto,
  não usado como fallback", e oferece o modo privado. A consulta de teste roda pelo preset
  "Privado" (G01) e responde pelo modelo local.
- **Ações:** copiar comandos sugeridos (a tela nunca executa instalação); pular passos; gravar
  configuração (G08; na MVP, gera o trecho de `alfred.conf`/JSON para o usuário colar).
- **Estados:** *vazio*: nada detectado. *Carregando*: detecção. *Erro*: alfred fora do ar.
  *Degradado*: detecção parcial (Ollama fora; GPU desconhecida), seguindo com o que existe.
- **Endpoints:** ✅ `/healthz`, ✅ `/v1/harness/provedores`, ✅ `/v1/harness/reservas` (dispositivos),
  ❌ login dos CLIs (G06), ❌ gravar configuração (G08), ❌ diagnóstico (G11).
- **Configurações:** todas as de provedores, runtimes e modo.

### 3.3 Visão geral — MVP
- **Objetivo:** saber em 5 segundos se está tudo pronto e quanto foi gasto.
- **Features:** F11, F16, F09, F03, F12, F20.
- **Fluxo:** o cartão de custo mostra "≥ US$ 0,06 · 3 chamadas sem custo (Codex)"; clicar abre
  Custos filtrado por provedor. O cartão "Decisões: 1" abre a Caixa.
- **Ações:** nova consulta; abrir decisões, jobs e diagnóstico.
- **Estados:** *vazio*: "nenhuma chamada ainda", com atalho. *Carregando*: esqueleto. *Erro*:
  conexão. *Degradado*: Ollama fora, com o cartão "fallback local indisponível" e link para
  Modelos.
- **Endpoints:** ✅ `/healthz`, ✅ `provedores`, ✅ `decisoes`, ✅ `telemetria`, ❌ `GET /v1/jobs` (G05).
- **Configurações:** `ALFRED_MODO`, `ALFRED_HISTORICO`.

### 3.4 Nova consulta — MVP
- **Objetivo:** pedir uma subtarefa e receber um artefato validado, sabendo o que sai da máquina e
  o que custa.
- **Features:** F01, F02, F03, F24 (presets), F06, F04, F07, F08/F09, F10/F11, F12, F13.
- **Elementos:** tarefa; contexto; conversa (nova ou existente); **preset** (G01); `request_id`
  gerado; resumo antes de enviar ("destino inicial: Claude CLI · envia para fora · custo informado
  depois"); orçamento restante da conversa.
- **Fluxos combinados:**
  1. **Preset "JSON estrito" + reparo + orçamento.**
     - O Claude devolve JSON quebrado. A tela mostra "validação reprovou no frontier; reparando
       com modelo local".
     - O local acerta na 2ª tentativa. O resultado aparece como "validado (sintaxe) · fonte:
       local · 3 tentativas".
     - O custo aparece como "≥ US$ 0,01 · 1 sem custo" e o cabeçalho atualiza o orçamento para 2/5.
     - Precisa de G01 e G03; G02 para mostrar a fase ao vivo.
  2. **Fallback + recusa no mesmo pedido.**
     - O Claude estoura timeout e o local entra, mas o modelo local responde com uma recusa.
     - A tela não mostra erro: mostra "o modelo local recusou; decida" e leva à Caixa de decisões.
       Nenhuma outra geração acontece antes da escolha.
  3. **Orçamento esgotado no meio.**
     - Conversa com 1 chamada restante. O frontier falha por limite de taxa e o fallback local
       precisaria de outra chamada.
     - Resultado: 429 `insufficient_quota`. A tela sugere "nova conversa" ou mostra o limite (do
       operador) e não reenvia sozinha.
  4. **Reenvio acidental.** Duplo clique ou recarregar a página com o mesmo `request_id` devolve
     o mesmo resultado, sem cobrar de novo. Se o usuário editou o texto, a tela gera um
     `request_id` novo; um 409 `idempotency_conflict` vira "isto já foi enviado com outro texto",
     com um botão para gerar id novo.
- **Ações:** enviar (sempre com `agendar: true`, para ser cancelável: G04 contornado); cancelar
  (`DELETE /jobs/<id>`); copiar como curl; abrir no Histórico.
- **Estados:** *vazio*: formulário. *Carregando*: "executando" genérico (fases só com G02).
  *Erro*: tabela de erros do `ux-harness.md`. *Degradado*: modo privado sem modelo local, com o
  aviso "nenhum destino disponível neste modo" antes de enviar. *Resultado*: `tool_result`
  validado ou `unchecked_output` com aviso.
- **Endpoints:** ✅ `POST /v1/harness/run`, ✅ `/jobs/<id>`, ✅ `orcamento`, ✅ `provedores` (destinos),
  ❌ perfis (G01), ❌ fases (G02), ❌ tentativas (G03), ❌ reabrir por `request_id` (G17).
- **Configurações:** `cli`, `validator_mode`/`validator_id`, `max_retries`, `timeout_s`,
  `total_budget_s`, `max_calls`, `max_cost_usd`, `constraints`, `permissions`, `ALFRED_MODO`,
  `--timeout` (prazo para virar ticket).

### 3.5 Jobs e tickets — MVP
- **Objetivo:** acompanhar e cancelar trabalhos longos.
- **Features:** F03, F01, F09, F02.
- **Fluxo:** a consulta agendada vira ticket; o usuário sai, volta, abre Jobs e vê "executando
  4 min". O ticket termina em `awaiting_user_choice` e a linha oferece "Decidir".
- **Ações:** abrir, cancelar (encerra o processo do CLI), ir para a decisão.
- **Estados:** *vazio*: "nenhum ticket". *Erro*: "ticket expirou ou o alfred reiniciou" (tickets
  não sobrevivem a restart; o resultado do harness, sim, via G17). *Degradado*: depois de
  recarregar a página, só aparecem os tickets que a página conhecia (sem G05).
- **Endpoints:** ✅ `GET/DELETE /jobs/<id>`, ❌ listagem (G05), ❌ fase (G02), ❌ reabrir por
  `request_id` (G17).
- **Configurações:** `ALFRED_JOB_TETO`, `--job-ttl`, `--jobs-max`, `--timeout`.

### 3.6 Caixa de decisões — MVP
- **Objetivo:** resolver recusas com escolha consciente: destino, envio externo e custo à vista.
- **Features:** F08, F09, F10, F11, F12, F02.
- **Fluxo principal:** o passo a passo está em `ux-harness.md` (Fluxo da Caixa de decisões).
- **Fluxos combinados:**
  1. **Recusa + orçamento.** Restam 0 chamadas. As opções de "Consultar outra IA" aparecem
     desabilitadas ("orçamento da conversa esgotado"); Encerrar e Reformular continuam ativos.
  2. **Recusa incerta + modo privado.** "Possível recusa (incerta: classificador indisponível)",
     com só o destino local oferecido. O usuário confirma e o filho roda localmente.
  3. **Escolha errada e correção.** Um destino que sumiu da configuração dá 400 e a decisão
     continua aberta; o usuário escolhe outro e funciona. Repetir a mesma escolha devolve o mesmo
     resultado; uma escolha diferente depois de decidida dá 409 e mostra o resultado original.
  4. **Reformular.** Abre Nova consulta com a pergunta preenchida (G18), como pedido novo e
     `request_id` novo; a decisão é encerrada.
- **Ações:** Encerrar · Reformular · Consultar outra IA (por destino) · Cancelar decisão. A
  confirmação de destino externo é obrigatória.
- **Estados:** *vazio*: "nenhuma decisão pendente". *Carregando*. *Erro*: 403 "decisão de outro
  usuário", 410 "prazo encerrado; nada foi enviado". *Degradado*: decisões vindas da bridge com
  outro `--state-dir` não aparecem (G24).
- **Endpoints:** ✅ `GET /v1/harness/decisoes`, ✅ `GET/POST/DELETE /v1/harness/escolhas/<id>`,
  ✅ `orcamento`, ❌ pergunta para reformular (G18).
- **Configurações:** `choice_targets`, `choice_ttl_s`, `refusal_detector.*`, `max_calls`,
  `max_cost_usd`, `ALFRED_MODO`.

### 3.7 Histórico e auditoria — MVP
- **Objetivo:** encontrar o que foi pedido, quem respondeu, quanto custou e por quê.
- **Features:** F15, F11, F01, F09 (ligação pai/filho), F02.
- **Fluxo:** filtrar "harness · Codex · últimos 7 dias" (G12). A linha mostra "custo desconhecido"
  e, ao abrir o resultado (G17), as tentativas (G03) e o pai que gerou o filho após a recusa.
- **Ações:** filtrar, abrir conversa, abrir resultado, apagar conversa (confirmação dupla),
  exportar JSON.
- **Estados:** *vazio*: "histórico desligado" (`ALFRED_HISTORICO=0`) ou "nada ainda". *Erro*: 403
  remoto sem token. *Degradado*: linhas antigas migradas mostram "custo desconhecido (migrado)".
- **Endpoints:** ✅ `/v1/historico`, ✅ `/v1/conversas`, ✅ `/v1/exportar`, 🟡 filtros (G12),
  ❌ resultado detalhado (G17), ❌ tentativas (G03).
- **Configurações:** `ALFRED_HISTORICO`, `ALFRED_DB`.

### 3.8 Esteiras / backlog — v2
- **Objetivo:** acompanhar execuções do controlador (ex.: 40/40 do harness, ou outro repositório).
- **Features:** F19.
- **Fluxo:** ver a tarefa ativa, as prontas e o último checkpoint; copiar o comando
  `executar-backlog.sh iniciar`. Concluir continua no terminal, porque exige revisão.
- **Estados:** *vazio*: "nenhuma execução preparada". *Degradado*: execução de outro repositório,
  com o caminho mostrado.
- **Endpoints:** ❌ G10.
- **Configurações:** `--repo`, `--pacote`, `--tasks`, `backlog.json`.

### 3.9 Modelos, runtimes e hardware — MVP (leitura)
- **Objetivo:** entender por que o fallback usou (ou não) um modelo e se cabe na memória.
- **Features:** F05, F20, F21, F12.
- **Fluxo combinado:** durante uma consulta em fallback, a reserva aparece ("qwen 5,2 GiB em
  gpu:0, expira em 9 min") e some ao terminar. Se nada coube, a tela mostra o motivo: "não cabe
  em gpu:0 (5900 MiB > 4800 livres)" (G23) e a sugestão de provisionamento (G11).
- **Ações:** atualizar inventário; copiar sugestão (nunca executa).
- **Estados:** *vazio*: "nenhum runtime configurado". *Degradado*: `nvidia-smi` ausente (GPU
  desconhecida); Ollama fora (runtime indisponível).
- **Endpoints:** ✅ `provedores`, ✅ `reservas`, ❌ tier e rejeições (G23), ❌ diagnóstico (G11).
- **Configurações:** `runtime_endpoints`, `model_requirements`, `resources`, `tier`.

### 3.10 Validadores e sandbox — v2
- **Objetivo:** saber o que valida cada saída e se o sandbox pode rodar testes.
- **Features:** F06, F14, F07.
- **Elementos:** modo de validação; validadores registrados; engine e imagem; rede **desligada
  (travada, sem controle)**; limites.
- **Estados:** *degradado*: sem engine ou sem imagem ("validação funcional indisponível; saídas
  ficam `produced_unchecked`", com o comando sugerido e não executado).
- **Endpoints:** ❌ G09, ❌ G21.
- **Configurações:** `validator_mode`, `validator_id`, limites de sandbox.

### 3.11 Contexto e privacidade — MVP (leitura)
- **Objetivo:** confiar no que sai da máquina.
- **Features:** F12, F13, F09 (`external_send`).
- **Elementos:** modo e o que ele bloqueia; destinos com envio externo; constraints e permissões
  (`tools=false`); redação de segredos sempre ligada; classificador local.
- **Estados:** *degradado*: modo normal com destinos externos, com o selo "estes destinos enviam
  dados para fora".
- **Endpoints:** ✅ `provedores` (modo, destinos, classificador), ❌ constraints/permissões (G07),
  ❌ trocar modo (G22).
- **Configurações:** `ALFRED_MODO`, `constraints`, `permissions`, `choice_targets`.

### 3.12 Custos e telemetria — MVP
- **Objetivo:** ver gasto por provedor sem esconder o desconhecido.
- **Features:** F11, F16, F10.
- **Fluxo:** Claude com custo conhecido e Codex sem custo dão o total "≥ US$ 0,06 · 3 chamadas sem
  custo". A tela nunca mostra "US$ 0,06" sozinho.
- **Estados:** *vazio*: "nenhuma chamada". *Degradado*: histórico desligado (só contadores do
  processo).
- **Endpoints:** ✅ `telemetria`, ✅ `/healthz`, ❌ período (G13), ❌ lista de conversas (G20).
- **Configurações:** `max_cost_usd`, `ALFRED_HISTORICO`.

### 3.13 API, bridge e integrações — v2
- **Objetivo:** integrar outros programas sem expor segredo.
- **Elementos:** endereços; exemplos de curl; schema v2 da bridge; token e segredo HMAC como
  "configurado/ausente".
- **Endpoints:** ✅ `/healthz` (com token), ❌ G07.
- **Configurações:** `ALFRED_TOKEN`, `HARNESS_BRIDGE_AUTH_SECRET`, `--state-dir` da bridge (G24).

### 3.14 Diagnóstico — v2 (parte no MVP via Onboarding)
- **Objetivo:** resolver "não funciona" sem abrir o terminal.
- **Elementos:** CLIs (versão e login), runtimes, engine de container, permissões das pastas,
  últimas falhas por código, sugestões.
- **Endpoints:** ✅ `provedores`, ✅ `telemetria`, ❌ G06, ❌ G09, ❌ G11.

### 3.15 Configurações — v2 (leitura no MVP)
- **Objetivo:** ver e, na v2, mudar a configuração com validação, sabendo o que exige reinício.
- **Seções:** as 14 do `ux-harness.md`, mais **Presets** (G01).
- **Estados:** a MVP é somente leitura, com segredos como "configurado/ausente" e "reinicie para
  aplicar" em tudo que é do operador.
- **Endpoints:** ❌ G07, ❌ G08, ❌ G01.

---

## 4. Matriz feature × tela

`P` = principal · `S` = secundária (exibe ou usa) · vazio = não aparece.

| Feature | Shell | Onboard | Visão | Nova | Jobs | Decisões | Histórico | Esteiras | Modelos | Valid. | Privac. | Custos | API | Diag. | Config. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| F01 consulta | | S | S | P | S | | S | | | | | | S | | |
| F02 idempotência | | | | P | S | S | S | | | | | | S | | |
| F03 ticket | S | | S | S | P | S | | | | | | | | | S |
| F04 fallback | | | | P | S | | S | | S | | | | | S | S |
| F05 reserva | | S | | S | | | | | P | | | | | S | S |
| F06 validação/reparo | | | | P | | | S | | | P | | | | S | S |
| F07 decisor | | | | S | | | S | | | S | | | | | S |
| F08 recusa | | | | S | S | P | S | | | | S | | | | S |
| F09 escolha | S | | S | S | S | P | S | | | | S | | | | S |
| F10 orçamento | P | | S | P | | P | | | | | | P | | | S |
| F11 custo | S | | P | S | | P | P | | | | | P | | | |
| F12 modo | P | P | S | S | | S | | | S | | P | | | | S |
| F13 privacidade | | S | | S | | | | | | | P | | | | S |
| F14 sandbox | | | | | | | | | | P | S | | | P | S |
| F15 histórico | | | S | S | | | P | | | | | S | | | S |
| F16 telemetria | | | P | | | | | | | | | P | | S | |
| F17 acesso | P | P | | | | S | S | | | | | | P | P | S |
| F18 bridge | | | | | | S | | | | | | | P | | S |
| F19 backlog | | | | | | | | P | | | | | | | S |
| F20 hardware | | P | S | | | | | | P | | | | | P | S |
| F21 provisionamento | | P | | S | | | | | P | S | | | | P | |
| F22 ponte legada | | | S | | S | | S | | | | | S | P | | S |
| F23 chaves | S | P | | | | | | | | | | | P | P | S |
| F24 presets | | S | | P | | | | | | | | | | | P |

---

## 5. Jornadas E2E (atravessam telas)

Nome = futuro teste E2E. "Depende" = gaps que precisam existir para a jornada ser testável.

| Teste | Jornada | Assertivas principais | Depende |
|---|---|---|---|
| `e2e_ux_01_primeiro_uso_privado` | Onboarding → Contexto/privacidade → Nova consulta (preset Privado) → Histórico | modo privado no Shell; zero chamada a CLI; resposta local; custo 0 conhecido no Histórico | G01, G06, G16 |
| `e2e_ux_02_preset_json_reparo_orcamento` | Nova consulta (JSON estrito) → Histórico → Custos | frontier reprovado; local repara na 2ª tentativa; "3 tentativas"; orçamento 2/5 no Shell; total "≥" com custo desconhecido | G01, G03, G17 |
| `e2e_ux_03_recusa_destino_externo_custo_desconhecido` | Nova consulta → Shell (selo) → Caixa → confirmação → Histórico | 202; nada gerado antes da escolha; confirmação mostra "envia para fora" e "custo desconhecido"; filho com `parent_request_id`; uma chamada filha | — (MVP) |
| `e2e_ux_04_recusa_orcamento_esgotado` | Nova consulta (conversa com 1 chamada) → Caixa → Custos | "Consultar outra IA" desabilitado; 429 se forçado; nenhum envio | — |
| `e2e_ux_05_fallback_reserva_visivel` | Nova consulta (CLI com limite de taxa) → Modelos/hardware durante a execução → Jobs | reserva aparece e some; fonte local; Retry-After respeitado | G02 (opcional) |
| `e2e_ux_06_ticket_longo_cancelar` | Nova consulta (agendar) → sair → Jobs → cancelar | 202 ticket; cancelar encerra o processo; estado "cancelado"; nada gravado como sucesso | G05 |
| `e2e_ux_07_reenvio_idempotente_e_conflito` | Nova consulta (duplo envio) → editar → reenviar | mesmo resultado sem nova chamada; 409 `idempotency_conflict` vira "gerar id novo" | — |
| `e2e_ux_08_escolha_invalida_depois_valida` | Caixa (destino removido) → Caixa (destino válido) → escolha diferente | 400 sem consumir; sucesso; 409 mostra o resultado original | — |
| `e2e_ux_09_recusa_incerta_privado` | Nova consulta (soft) → Caixa | "possível recusa (incerta)"; só destino local; filho local | — |
| `e2e_ux_10_acesso_token_e_remoto` | Shell sem token → 401 → token → telas carregam; cliente remoto sem token → 403 | `/healthz` mínimo sem token; nenhuma tela mostra o token | G15, G16 |
| `e2e_ux_11_setup_required_diagnostico` | Nova consulta (sem modelo local) → Diagnóstico → Modelos | 503 com sugestões; nada instalado; link para configuração | G11 |
| `e2e_ux_12_sandbox_ausente_unchecked` | Nova consulta (validação funcional) → Validadores/sandbox | `produced_unchecked` com aviso; tela mostra sandbox indisponível e rede travada | G09 |
| `e2e_ux_13_esteira_somente_leitura` | Esteiras → Diagnóstico | 40/40 lido; nenhum botão de concluir | G10 |
| `e2e_ux_14_bridge_e_caixa_compartilham_estado` | API/bridge (exemplo HMAC) → Caixa | decisão criada pela bridge aparece quando `--state-dir` = `ALFRED_HARNESS_ESTADO` | G24 |
| `e2e_ux_15_custos_mistos` | Duas consultas (Claude e Codex) → Visão geral → Custos | nunca "US$ X" sozinho com parcela desconhecida | — |
| `e2e_ux_16_reformular_preenchido` | Caixa → Reformular → Nova consulta | pergunta preenchida; `request_id` novo; decisão encerrada | G18 |

---

## 6. Validação contra o repositório e o `docs/ux-harness.md`

O que este blueprint **corrige** em relação ao `ux-harness.md`:

1. **"Nova consulta: carregando com fases (frontier → classificação → validação → fallback)."**
   O backend não expõe fases do harness, só "executando". Ficou como G02, e a MVP mostra um
   estado genérico.
2. **"Nova consulta: cancelar."** Uma chamada síncrona do harness não é cancelável. A MVP sempre
   envia `agendar: true` e cancela pelo ticket (G04).
3. **"Reformular abre Nova consulta com o texto editável."** A decisão não devolve a pergunta
   (G18).
4. **"Contexto e privacidade: padrões de redação ativos, constraints, permissões."** Não há
   endpoint (G07). A redação é fixa no código e pode ser descrita estaticamente.
5. **Presets** não existiam no `ux-harness.md` nem no backend (G01). É o maior gap para os fluxos
   pedidos.
6. **Shell e Onboarding** são novos aqui. O Onboarding precisa do login dos CLIs (G06).
7. **Jobs após recarregar a página** precisa de listagem (G05). O `ux-harness.md` já marcava como
   v2; aqui vira bloqueio da MVP de Jobs.
8. **Reabrir resultado por `request_id`** (G17) não constava e é necessário para ligar Histórico,
   Jobs e Decisões.

Confirmado no código, sem divergência: endpoints de leitura do MVP (`provedores`, `reservas`,
`orcamento`, `decisoes`, `telemetria`); 409 `choice_consumed` e `idempotency_conflict`; `/healthz`
mínimo sem token; custo desconhecido como `null`; modelos `:cloud` fora do fallback; sandbox com
rede desligada e sem privilégio (verificado com Docker real).

---

## 7. Para aprovar (histórico — decidido em A1–A5)

1. **Escopo da MVP de telas:** Shell, Onboarding, Visão geral, Nova consulta, Jobs, Caixa de
   decisões, Histórico, Modelos/hardware (leitura), Contexto/privacidade (leitura) e Custos.
2. **Gaps a implementar antes ou junto da Fase E (bloqueiam a MVP):** G01 presets, G05 listar jobs,
   G06 login dos CLIs, G07 configuração efetiva, G15 defesa do navegador, G16 servir `/ui`, G17
   reabrir resultado e G18 pergunta na decisão. Os demais ficam para a v2.
3. **Presets:** definidos só pelo operador e nunca afrouxando restrições. Exemplos iniciais:
   "Rápido" (sem validação), "JSON estrito", "Código Python", "Privado (só local)" e "Econômico"
   (`max_calls` 2).
4. **Token com a UI:** exigir `ALFRED_TOKEN` sempre que `/ui` estiver habilitado (recomendado).
