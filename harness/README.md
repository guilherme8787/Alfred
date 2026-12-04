# alfred-harness

Módulo Python (3.10+, somente biblioteca padrão) que executa uma subtarefa num **CLI
frontier** (Claude Code ou Codex), detecta recusas, valida o artefato e, **apenas em
falha técnica recuperável**, recorre a um **modelo local** (Ollama, LM Studio, vLLM)
escolhido por recursos reais de hardware. Recusa do provedor **nunca** dispara fallback
automático: abre `awaiting_user_choice`, e só uma escolha explícita e autenticada do
usuário cria **uma** consulta filha a outra IA.

Este pacote não altera a ponte Alfred existente (`/run`, `/v1/chat/completions`) e não
implementa UI (Wails ou outra): oferece uma API Python e uma bridge JSON
(stdin/stdout) que qualquer chamador pode apresentar ao usuário.

## Uso rápido (Python)

```python
from harness.contracts.config import HarnessConfig
from harness.contracts.protocols import CancelToken
from harness.integration.composition import build_dependencies
from harness.orchestration.harness import execute_harness, resume_with_choice

config = HarnessConfig.from_json(open("examples/config.example.json").read())
deps = build_dependencies(config, state_dir="/tmp/harness-state", verified_actor_id="usuario-1")
result = execute_harness("Gere um JSON com nome e idade", "", config, deps,
                         request_id="req-1", cancel_token=CancelToken(),
                         conversation_id="conv-1", actor_id="usuario-1")
if result.valid:
    usar(result.tool_result)          # somente valid=true
elif result.status.value == "awaiting_user_choice":
    mostrar(result.user_choice_request)  # Encerrar / Reformular / Consultar outra IA
```

## Bridge JSON

```bash
python3 -m harness.integration.bridge --state-dir DIR --config cfg.json < requisicao.json
# ou, instalado: harness-bridge --state-dir DIR --config cfg.json < requisicao.json
```

Schema, fluxo de escolha, assinatura e códigos de saída: [docs/SCHEMA_V2.md](docs/SCHEMA_V2.md).
Integração e composição: [docs/INTEGRATION.md](docs/INTEGRATION.md).

## Fluxo de decisão (resumo)

| Evento | Resultado | Fallback automático |
|---|---|---|
| Timeout / indisponível / rate limit / artefato inválido / OOM | erro técnico, retry limitado com budget | sim, se política `clear` |
| Recusa do provedor (hard, soft exit=0, semântica) | `awaiting_user_choice` | **não**; só escolha explícita |
| Detector incerto/indisponível | `awaiting_user_choice` com incerteza visível | não |
| Bloqueio aplicável do produto | `policy_blocked` (terminal, sem override) | não |
| Avaliação de política pendente | `review_required` | não |
| Sem runtime/modelo compatível | `setup_required` + sugestões (nada é instalado) | não |
| Cancelamento | `cancelled` | não |

A detecção de recusa é uniforme para qualquer provedor, país ou idioma e não julga a
legitimidade da pergunta.

## Testes

```bash
cd harness
python3 -m unittest discover -s tests -p 'test_*.py' -v   # suite offline (sem rede, GPU ou provedor)
python3 -m compileall -q src
HARNESS_E2E=1 python3 -m unittest tests.e2e.test_real_runtimes -v        # opt-in: runtime local real
HARNESS_E2E_FRONTIER=claude python3 -m unittest tests.e2e.test_real_runtimes  # opt-in: envia a fornecedor externo
```

A aprovação offline e o smoke real são gates separados; ver
[docs/EVIDENCE.md](docs/EVIDENCE.md) e [docs/LIMITATIONS.md](docs/LIMITATIONS.md).
