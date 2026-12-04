# Integração

## Camadas

| Pacote | Conteúdo |
|---|---|
| `harness.contracts` | `HarnessConfig`, records v2 (`HarnessResult`, `RefusalAssessment`, `UserChoiceRequest`, `UserChoice`...), Protocols, `CancelToken`, relógio |
| `harness.frontier` | executor de subprocessos sem shell, normalização, detector de recusas, adapters Claude/Codex |
| `harness.hardware`, `harness.models` | NVIDIA/CPU/memória unificada, cache, tiers indicativos, seleção por footprint e reservas |
| `harness.runtimes` | adapters Ollama/LM Studio/vLLM, registro unificado, diagnóstico de provisionamento |
| `harness.execution` | contexto, minimização, executor local, artefatos, isolamento/sandbox |
| `harness.validators` | JSON, Python (`ast.parse`), Bash (`bash -n`), registro, schema e testes funcionais em sandbox |
| `harness.orchestration` | máquina de estados, retry/budget/idempotência, decisor, `execute_harness`, `resume_with_choice` |
| `harness.telemetry` | logs JSON com allowlist, métricas com custo desconhecido explícito |
| `harness.integration` | composition root, armazenamento em arquivo, bridge JSON |

## Composition root

`build_dependencies(config, state_dir, verified_actor_id=..., cwd=..., policy_evaluator=...,
decision_engine_hook=..., presentation_adapter=..., custom_validators=...)` monta os
adapters reais. Pontos de extensão do chamador:

- `policy_evaluator`: **regras aplicáveis do produto** (`clear|blocked|ambiguous`). Recusa do fornecedor não entra aqui.
- `decision_engine_hook`: decisor técnico do próprio chamador; no máximo uma chamada, após esgotamento técnico, nunca para recusa.
- `presentation_adapter`: recebe `UserChoiceRequest` para exibir (CLI, API ou UI futura).
- `custom_validators`: objetos confiáveis registrados por código (nunca nomes vindos de payload).

O detector semântico só usa backend quando `refusal_detector.model_id` aponta para um
endpoint Ollama da allowlist; nenhum modelo é instalado. Sem classificador, suspeitas
heurísticas viram `uncertain`.

## Fluxo de escolha para qualquer chamador

1. `execute_harness` → `awaiting_user_choice` com `user_choice_request` (destinos da configuração confiável, envio externo, custo conhecido ou `null`) e `refusal_presentation` sanitizada.
2. O chamador mostra **Encerrar**, **Reformular pergunta** e **Consultar outra IA**.
3. O usuário decide; o chamador autentica o ator pelo **próprio** canal e chama `resume_with_choice(UserChoice(...), deps)` (ou a operação `resume` da bridge).
4. Uma escolha válida cria **uma** solicitação filha (`parent_request_id`, `choice_id`) com a mesma pergunta, contexto, permissões e constraints e o mesmo budget da conversa. Nova recusa volta a esperar. Expirada, cancelada, consumida, de outro usuário, destino desconhecido ou contexto alterado ⇒ zero geração.

## Alfred

- Não há alteração em `alfred.py`, `/run` ou `/v1/chat/completions`.
- O futuro Alfred Go chama a bridge como processo (`harness-bridge`), injeta `HARNESS_BRIDGE_AUTH_SECRET` e assina os envelopes (exemplo Go em `examples/README.md`).
- A UI Wails **não** faz parte deste pacote.

## CI

O workflow está em `harness/.github/workflows/ci.yml` (ownership da tarefa QLT-04). O GitHub só executa
workflows em `.github/workflows/` na raiz do repositório: para ativar, o integrador copia/move o arquivo
para a raiz em uma mudança revisada (a ação usa `working-directory: harness`).
