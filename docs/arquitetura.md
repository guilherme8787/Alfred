# Arquitetura do Alfred

Documento do projeto conversacional. As regras abaixo vêm das fases anteriores e continuam
valendo; o brief vigente é [`brief-fase-s.md`](brief-fase-s.md) (Fase S, simplificação — decisão D8
do operador), sobre o [`brief-novo-projeto.md`](brief-novo-projeto.md); as decisões de execução ficam em
[`decisoes-execucao.md`](decisoes-execucao.md).

## Regime da conversa (D8)

O que o agente pode fazer na máquina da pessoa é uma escolha por conversa, nunca uma obrigação:

| Regime | Escrita | Comandos | Aprovações |
|---|---|---|---|
| **Livre** (padrão de instalação e conversa nova) | direto na pasta, com ponto de retorno (cópia) antes de editar | na pasta (ou no sandbox, se ligado) | nenhuma; só comando destrutivo óbvio fora da pasta pede uma confirmação |
| **Equilibrado** | direto na pasta, depois de aprovar o diff | consulta automática; o resto pede | antes de escrever e de efeito externo |
| **Protegido** | só na worktree, commit com diff aprovado | sempre no sandbox | plano, diff, aplicar e efeito externo (o comportamento da 2.0) |

"Negar" configurado num projeto vale em qualquer regime. Conversas que já existiam na 2.0 migram para
Protegido (nada configurado se perde); conversa nova nasce no padrão (`preferencias.regime_padrao`).

## Peças

```
app/ (Electron)                         backend/ (Python, só biblioteca padrão)     harness/ (pacote Python)
┌────────────────────────┐  IPC com     ┌──────────────────────────────┐            ┌─────────────────────────┐
│ renderer React (sem     │  allowlist   │ alfred.py: API local em      │  importa   │ roteador de provedores, │
│ token, CSP estrita)     │────────────▶ │ 127.0.0.1, token, Host/Origin │──────────▶ │ validadores, sandbox,   │
│ processo principal:     │  HTTP+token  │ alfred_harness.py: rotas     │            │ recusa → escolha,       │
│ cofre, sidecar, bandeja │◀──────────── │ /v1/harness/*, conversas…    │            │ orçamento, auditoria    │
└────────────────────────┘     SSE      │ esteiras/: controlador       │            └─────────────────────────┘
                                         └──────────────────────────────┘
                                          SQLite local (0600) + estado do harness
```

- O app sobe o backend como **sidecar** (binário PyInstaller no pacote; `python3 backend/alfred.py`
  em desenvolvimento) numa porta efêmera de 127.0.0.1. O token é gerado por instalação, fica
  cifrado com `safeStorage` e só é enviado depois que o próprio filho anuncia o `bind`.
- O renderer não vê o token: toda chamada passa por um proxy IPC com allowlist de método, rota e
  parâmetros de consulta.
- A API local (`/run`, `/v1/chat/completions`, `/v1/harness/*`) é detalhe interno; continua
  testada porque é a mesma superfície que o app usa.

## Invariantes de segurança e privacidade

1. Tudo é local: sem servidor compartilhado, sem contas, sem telemetria externa.
2. Token obrigatório em todas as rotas, exceto `/healthz` mínimo; `Host` e `Origin` conferidos;
   corpo só com `Content-Type: application/json`.
3. Modos `privado` e `offline` valem em todas as rotas: só destino local passa; o resto é recusado
   com erro classificado.
4. Um destino com `external_send: false` nunca recebe dados.
5. Sandbox: rede desligada, sem `--privileged`, sem socket do Docker. Só a **aprovação** é
   configurável (manual, automática, automática só com testes verdes). Desde a Fase S o sandbox é
   opcional fora do regime Protegido; quando usado, o isolamento é o mesmo e não afrouxa.
6. Custo desconhecido nunca é mostrado nem gravado como zero.
7. Nada é instalado automaticamente (modelo, runtime, imagem ou dependência de sistema): a falta
   vira estado degradado visível, com o comando sugerido.
8. Segredos (chaves, token, HMAC) nunca aparecem em log, erro, telemetria, memória, snapshot de
   contexto ou índice de busca.
9. Presets e skills nunca afrouxam restrições: limites ficam no mínimo, constraints só somam,
   destinos só encolhem; o preset entra na impressão digital de idempotência.

## Recusa do provedor (contrato 1.1, resumido)

- Recusa detectada **ou incerta** abre `awaiting_user_choice`; nenhuma geração alternativa
  acontece antes da escolha explícita do usuário ("Encerrar", "Reformular", "Consultar outra IA").
- Cada escolha autoriza **uma** chamada filha (`parent_request_id`, `choice_id`), preservando
  pergunta, contexto, proveniência, permissões e constraints, no **mesmo saldo** da conversa.
- Bloqueio aplicável do produto continua `policy_blocked`, sem override por consentimento;
  avaliação pendente continua `review_required`.
- A regra é uniforme entre provedores e países; detecção não julga a legitimidade da pergunta.
- Decisões pendentes nunca expiram (`choice_ttl_s` efetivo de 100 anos).

## Modelos locais

Tamanho em disco não prova que o modelo cabe na VRAM: o seletor considera contexto, KV cache,
quantização, margem e reservas concorrentes. Sem memória estimada declarada, o modelo local é
recusado com o motivo visível em Modelos. Na instalação sem `harness.json` (Fase S), o padrão faz o
papel do operador: fixa o primeiro modelo local do Ollama e declara como estimativa o tamanho do blob
+ 10%; o seletor continua somando KV cache e margem e conferindo a memória livre.

## Módulos da fase conversacional (backend)

| Módulo | Responsabilidade |
|---|---|
| `alfred_fontes.py` | diretórios alvo (validação, proibidos), listagem com `.gitignore`/globs, texto vs. binário, segredo, trechos |
| `alfred_projetos.py` | esquema SQLite até v6 com backup, projetos, conversas (regime, pasta, ajustes), diretórios, turnos (filho de recusa), snapshots, memória, artefatos, índice, busca FTS5, pacote de contexto, preferências, expurgo de comandos |
| `alfred_atalhos.py` | Fase S: atalhos em linguagem natural → comando `/`, pedido de ação × consulta, comando destrutivo e comando de consulta |
| `alfred_conversas.py` | rotas HTTP, executor de turnos (idempotente, retomada após reinício), decisão de recusa inline, eventos |
| `alfred_agente.py` | plano e passos por regime, papéis, reservas persistidas, aprovações, escrita direta com ponto de retorno e desfazer, comandos na pasta ou no sandbox, worktree, diff por trecho, importação |
| `alfred_tarefa.py` | interpretação de tarefas, validação de passos e reconhecimento de ferramentas locais |
| `alfred_avisos.py` | tradução de falhas e retomadas para avisos e ações na conversa |
| `alfred_versao.py` | versão do serviço e identificação da versão do aplicativo |
| `alfred_skills.py` | catálogo de instruções/skills/agentes, seleção por turno, adaptação por destino, uso registrado |
| `alfred_rag.py` | detecção de embedding local, vetores, busca híbrida e degradação para FTS5 |
| `alfred_supervisao.py` | supervisora: delegação, juiz, retrabalho, limites, escalação, pausa e intervenção |

Isolamento: memória, índice, catálogo e busca de contexto filtram pelo **escopo** (projeto, ou
`avulsa:<conversa>`) e pelas **raízes incluídas** na conversa. Escrita só na worktree do diretório
principal no Protegido, ou direto na pasta (Livre/Equilibrado) fora de `.git`, dos dados do Alfred e de
arquivos de segredo; sandbox recebe só a cópia do diretório principal (ou da worktree), sem segredos e
sem rede.

## Listagem da pasta enviada ao modelo (conversa sem diretório alvo)

Quando a conversa não tem diretório alvo principal (o caso da pasta pessoal), o contexto leva **só os nomes** do
primeiro nível da pasta (até 120; nada é lido nem indexado). Ficam de fora, e o turno conta quantos:

- **Nomes de segredo** (`alfred_fontes.RE_SEGREDO_NOME`, os mesmos que nunca são lidos nem indexados): `.env` e
  `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.kdbx`, `*.keystore`, `id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519` (e
  os `.pub`), `.netrc`, `.pgpass`, `.npmrc`, `.pypirc`, `credentials` e `credentials.*`, `secret.*`/`secrets.*`,
  `token.bin`.
- **Dados do próprio Alfred**: a pasta do banco, a de configuração e a de estado do harness — e qualquer pasta que as
  contenha (por exemplo `~/.config`).
- O que passar de 120 nomes.

O trabalho do turno mostra "N nome(s) enviados ao modelo, M fora" com o motivo de cada exclusão.
