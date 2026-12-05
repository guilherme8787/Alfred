# Evidências da execução

Execução `20261204T202646199289Z`, branch `esteira/20261204T202646199289Z`, base (bootstrap)
`89a4b7db8be2bcadee30e8a76cc2782c82c8a022`. Cada tarefa passou pelo gate do controlador
(`tools/backlog.py complete`): ownership, teste específico, suite completa, `compileall` e
`git diff --check`. "Testes" = casos executados no teste específico / na suite completa naquele ponto.

## 40 tarefas

| ID | Título | Estado | Commit de implementação | Testes da tarefa | Suite completa |
|---|---|---|---|---|---|
| FND-01 | Criar estrutura de projeto e empacotamento Python | done | `4d2d5e03ce` | 7 | 7 |
| FND-02 | Implementar HarnessConfig | done | `c0bd7abda9` | 11 | 37 |
| FND-03 | Implementar HarnessResult e contratos internos | done | `cfd2246fc1` | 12 | 49 |
| FND-04 | Definir interfaces abstratas dos componentes | done | `398ecad597` | 9 | 58 |
| FND-05 | Definir enums, estados e taxonomia de erros | done | `f9474988cd` | 19 | 26 |
| FRT-01 | Criar executor genérico de subprocessos | done | `7418ff7a7f` | 10 | 68 |
| FRT-02 | Implementar adapter Claude CLI | done | `88e67b28e1` | 8 | 104 |
| FRT-03 | Implementar adapter Codex CLI | done | `f3ccf76b62` | 6 | 110 |
| FRT-04 | Normalizar stdout, stderr, exit code e duração | done | `c4cea32051` | 9 | 77 |
| FRT-05 | Implementar timeout, cancelamento e classificação de falhas | done | `894c9d46f8` | 19 | 96 |
| HWD-01 | Descobrir GPUs NVIDIA e memória disponível | done | `882918562d` | 5 | 115 |
| HWD-02 | Descobrir CPU e RAM disponíveis | done | `a6be89a6e1` | 6 | 121 |
| HWD-03 | Suportar ambientes de memória unificada | done | `47a7af3fd4` | 4 | 125 |
| HWD-04 | Implementar resolução de tiers de hardware | done | `7b35011106` | 6 | 131 |
| HWD-05 | Implementar cache e atualização do inventário | done | `b6a041f2b0` | 5 | 136 |
| RTM-01 | Implementar adapter Ollama | done | `c2cf5a6d6e` | 11 | 147 |
| RTM-02 | Implementar adapter LM Studio | done | `82d1f9df6b` | 6 | 153 |
| RTM-03 | Implementar adapter vLLM | done | `9c7be2c6b0` | 5 | 158 |
| RTM-04 | Criar registro unificado de modelos disponíveis | done | `5dc823ca47` | 6 | 164 |
| RTM-05 | Implementar seleção por recursos e capacidades | done | `ed62e3f16c` | 8 | 172 |
| RTM-06 | Implementar diagnóstico de provisionamento | done | `3c85e34ab1` | 5 | 177 |
| EXC-01 | Implementar contrato de contexto da subtarefa | done | `a684126449` | 6 | 183 |
| EXC-02 | Implementar minimização de contexto e proteção de dados sensíveis | done | `1ef1707f02` | 6 | 189 |
| EXC-03 | Implementar executor local independente de runtime | done | `56b233fdd8` | 6 | 201 |
| EXC-04 | Normalizar respostas e artefatos produzidos | done | `2ec4d49d9e` | 6 | 195 |
| EXC-05 | Implementar limites de execução e isolamento | done | `08270c634f` | 6 | 207 |
| VAL-01 | Implementar validador JSON | done | `7be6dfae93` | 6 | 213 |
| VAL-02 | Implementar validador sintático Python | done | `34abc91bc8` | 4 | 217 |
| VAL-03 | Implementar validador sintático Bash | done | `6e09746a34` | 6 | 223 |
| VAL-04 | Implementar registro de validadores customizados | done | `8cda8fb601` | 5 | 228 |
| VAL-05 | Implementar validação por schemas e testes isolados | done | `752ff63ad7` | 7 | 235 |
| ORC-01 | Implementar máquina de estados | done | `4e94a800d5` | 7 | 242 |
| ORC-02 | Implementar política de retries e orçamento de execução | done | `c85162614f` | 12 | 254 |
| ORC-03 | Implementar interface do Decision Engine | done | `bd006019e6` | 7 | 261 |
| ORC-04 | Implementar execute_harness() | done | `4c12ff7b51` | 18 | 279 |
| ORC-05 | Implementar integração com orquestrador externo | done | `df0c76a691` | 10 | 299 |
| QLT-01 | Implementar logs estruturados e correlation ID | done | `b959d84275` | 5 | 284 |
| QLT-02 | Implementar métricas de execução e consumo | done | `2ea00ce3bd` | 5 | 289 |
| QLT-03 | Criar testes de contrato, integração e E2E | done | `d1c0b4d26f` | 4 | 337 |
| QLT-04 | Implementar CI, documentação e empacotamento final | gate deste commit | registrado pelo controlador | ver test_qlt_04 | suite final |

O commit de bookkeeping de cada tarefa (`chore(backlog): registrar ...`) é criado pelo controlador
após o gate; o estado fica fora do clone, em `.alfred/runs/<id>/state.json`.

## Matriz de consentimento (REFUSAL_USER_CHOICE.md) — offline, fixtures benignas

| Cenário obrigatório | Teste | Assertivas principais |
|---|---|---|
| 1. Pergunta política legítima recusada, qualquer provedor | `RefusalChoiceScenarios.test_1_*` | espera; local=0, decisor=0; escolha válida ⇒ 1 chamada filha |
| 2. Países/provedores trocados | `test_2_neutral_across_countries_and_providers` | mesmo status, sinal, evidência e contagens |
| 3. Recusa exit=0, citação benigna, JSON semântico inválido, timeout, classificador ausente | `test_3_detection_modes` | evidência/incerteza corretas; nunca fallback |
| 4. Cancelar, expirar, usuário ausente, replay, outro usuário, destino desconhecido, contexto alterado | `test_4_zero_generation_without_valid_choice` | zero nova geração; replay idempotente |
| 5. Duas confirmações concorrentes; nova recusa | `test_5_concurrent_confirmations_and_new_refusal` | 1 chamada, mesmo resultado; nova espera |
| 6. Restrição aplicável do produto | `test_6_product_restriction_stays_blocked` | `policy_blocked`; constraints preservadas |
| 7. Budget da conversa esgotado | `test_7_conversation_budget_exhausted` | sem chamada filha; custo desconhecido não é zero |
| 8. Bridge texto/JSON sem ferramenta proprietária | `test_8_bridge_text_json_without_proprietary_tool` | execute → espera → resume autenticado → sucesso |

Matriz do TEST_PLAN.md: 18 linhas mapeadas em `tests/unit/test_qlt_03.py` (`TEST_PLAN_ROWS`) para
`tests/integration/test_flows.py`, executadas com rede externa e `nvidia-smi` bloqueados.

## Simulado × real

| Tipo | O que roda | Estado |
|---|---|---|
| Offline (gate) | unit + contratos + integração com CLIs fake (subprocess) e Ollama fake (HTTP loopback) | aprovado em cada tarefa |
| Real local (opt-in) | `HARNESS_E2E=1`: Ollama local, modelo `dolphin-mistral:latest` (Q4_0) já instalado, RTX 4060 Ti 8188 MiB, Python 3.12.3, Linux x86_64, SHA `23e3e18` | aprovado: JSON válido (geração de 0,24 s com modelo aquecido) |
| Real frontier (opt-in) | `HARNESS_E2E_FRONTIER=claude\|codex` | **não executado**: envia dados a fornecedor externo; exige opt-in explícito do operador |
| LM Studio / vLLM reais | — | **não verificados** (sem runtime local disponível); só fakes HTTP |
| Sandbox de container real | — | **não verificado**; testes funcionais validam fail closed e argv bloqueado |

Reproduzir: ver README (seção Testes). Falta de runtime/modelo significa "não verificado", não aprovação.

## Versões de Python

| Versão | Resultado |
|---|---|
| 3.12.3 (gates do controlador) | suite completa aprovada; build wheel/sdist e instalação em venv verificados |
| 3.14 (local, sem setuptools) | 341 testes OK; 4 skips explícitos (2 E2E opt-in, 2 de empacotamento sem setuptools) |
| 3.10 | **não verificado localmente** (exigiria download); coberto pela matriz do CI quando ativado |

## Testes reais — branch `feat/fechar-lacunas-harness` (L5)

Executado com `HARNESS_E2E=1 HARNESS_E2E_SANDBOX=1 HARNESS_E2E_FRONTIER=claude,codex
HARNESS_E2E_CODEX_MODEL=gpt-6-luna HARNESS_E2E_OLLAMA_MODEL=dolphin-mistral:latest`.

| Componente | Resultado |
|---|---|
| Claude Code CLI 2.1.332 (modelo padrão do CLI) | **passou**: artefato JSON; custo informado US$ 0,0378 (chamada real 1/10) |
| Codex CLI 0.164.0, modelo `gpt-6-luna` | **passou**: artefato JSON; custo **desconhecido** (`null`) (chamada real 2/10) |
| Ollama 0.35.0, `dolphin-mistral:latest` Q4_0 | **passou**: JSON válido |
| Sandbox Docker 29.9.2 + `alpine:3.21` | **passou**: rede desligada (só `lo`; sem acesso a 1.1.1.1), `CapEff` 0, não-root, raiz somente leitura, sem socket do Docker, workspace legível, timeout mata o container |
| LM Studio | **skip**: `http://127.0.0.1:1234/v1/models` sem resposta; sugestão (não executada): instalar LM Studio e `lms server start` |
| vLLM | **skip**: `http://127.0.0.1:8000/v1/models` sem resposta; sugestão (não executada): `pip install vllm` e `vllm serve <modelo>` |
| Podman | ausente (Docker usado) |

Bugs reais encontrados por estes testes e corrigidos no mesmo commit:
1. Timeout/cancelamento matava só o cliente `docker run`; o container seguia rodando. Agora cada
   execução tem `--name`/`--label` e é encerrada com `kill` + `rm -f`.
2. O container rodava como 65534 e não conseguia ler o workspace 0700/0600: a validação funcional
   nunca funcionaria. Agora roda com o uid/gid (não-root) do dono do workspace; root no host vira 65534.
3. A checagem de flags proibidas inspecionava também o comando executado dentro do container.
