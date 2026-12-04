# Backlog Alfred — 40 tarefas

Formato da proposta local de esteiras. Ler ALFRED.md antes de importar. Só o integrador altera marcas. Caminhos relativos à raiz do clone GWOP/Alfred.

- [x] [FND-01] Criar estrutura de projeto e empacotamento Python — ler backlog/harness-implementation/epics/01-foundation/FND-01.md
      arquivos: harness/.gitignore, harness/pyproject.toml, harness/src/harness/__init__.py, harness/tests/__init__.py, harness/tests/unit/__init__.py, harness/tests/contracts/__init__.py, harness/tests/integration/__init__.py, harness/tests/e2e/__init__.py, harness/tests/unit/test_fnd_01.py
- [x] [FND-05] Definir enums, estados e taxonomia de erros — ler backlog/harness-implementation/epics/01-foundation/FND-05.md (depende: FND-01)
      arquivos: harness/src/harness/contracts/errors.py, harness/tests/unit/test_fnd_05.py
- [x] [FND-02] Implementar HarnessConfig — ler backlog/harness-implementation/epics/01-foundation/FND-02.md (depende: FND-01, FND-05)
      arquivos: harness/src/harness/contracts/config.py, harness/tests/unit/test_fnd_02.py
- [x] [FND-03] Implementar HarnessResult e contratos internos — ler backlog/harness-implementation/epics/01-foundation/FND-03.md (depende: FND-01, FND-05)
      arquivos: harness/src/harness/contracts/result.py, harness/tests/unit/test_fnd_03.py
- [x] [FND-04] Definir interfaces abstratas dos componentes — ler backlog/harness-implementation/epics/01-foundation/FND-04.md (depende: FND-02, FND-03)
      arquivos: harness/src/harness/contracts/protocols.py, harness/tests/unit/test_fnd_04.py
- [x] [FRT-01] Criar executor genérico de subprocessos — ler backlog/harness-implementation/epics/02-frontier/FRT-01.md (depende: FND-04)
      arquivos: harness/src/harness/frontier/executor.py, harness/tests/unit/test_frt_01.py
- [x] [FRT-04] Normalizar stdout, stderr, exit code e duração — ler backlog/harness-implementation/epics/02-frontier/FRT-04.md (depende: FND-04)
      arquivos: harness/src/harness/frontier/normalize.py, harness/tests/unit/test_frt_04.py
- [x] [HWD-01] Descobrir GPUs NVIDIA e memória disponível — ler backlog/harness-implementation/epics/03-hardware/HWD-01.md (depende: FND-04)
      arquivos: harness/src/harness/hardware/nvidia.py, harness/tests/unit/test_hwd_01.py
- [x] [HWD-02] Descobrir CPU e RAM disponíveis — ler backlog/harness-implementation/epics/03-hardware/HWD-02.md (depende: FND-04)
      arquivos: harness/src/harness/hardware/cpu.py, harness/tests/unit/test_hwd_02.py
- [x] [HWD-03] Suportar ambientes de memória unificada — ler backlog/harness-implementation/epics/03-hardware/HWD-03.md (depende: FND-04)
      arquivos: harness/src/harness/hardware/unified.py, harness/tests/unit/test_hwd_03.py
- [x] [RTM-01] Implementar adapter Ollama — ler backlog/harness-implementation/epics/04-runtimes/RTM-01.md (depende: FND-04)
      arquivos: harness/src/harness/runtimes/ollama.py, harness/tests/unit/test_rtm_01.py
- [x] [RTM-02] Implementar adapter LM Studio — ler backlog/harness-implementation/epics/04-runtimes/RTM-02.md (depende: FND-04)
      arquivos: harness/src/harness/runtimes/lmstudio.py, harness/tests/unit/test_rtm_02.py
- [x] [RTM-03] Implementar adapter vLLM — ler backlog/harness-implementation/epics/04-runtimes/RTM-03.md (depende: FND-04)
      arquivos: harness/src/harness/runtimes/vllm.py, harness/tests/unit/test_rtm_03.py
- [x] [EXC-01] Implementar contrato de contexto da subtarefa — ler backlog/harness-implementation/epics/05-execution/EXC-01.md (depende: FND-04)
      arquivos: harness/src/harness/execution/context.py, harness/tests/unit/test_exc_01.py
- [x] [EXC-04] Normalizar respostas e artefatos produzidos — ler backlog/harness-implementation/epics/05-execution/EXC-04.md (depende: FND-04)
      arquivos: harness/src/harness/execution/artifacts.py, harness/tests/unit/test_exc_04.py
- [ ] [VAL-01] Implementar validador JSON — ler backlog/harness-implementation/epics/06-validation/VAL-01.md (depende: FND-04)
      arquivos: harness/src/harness/validators/json.py, harness/tests/unit/test_val_01.py
- [ ] [VAL-02] Implementar validador sintático Python — ler backlog/harness-implementation/epics/06-validation/VAL-02.md (depende: FND-04)
      arquivos: harness/src/harness/validators/python.py, harness/tests/unit/test_val_02.py
- [ ] [VAL-03] Implementar validador sintático Bash — ler backlog/harness-implementation/epics/06-validation/VAL-03.md (depende: FND-04)
      arquivos: harness/src/harness/validators/bash.py, harness/tests/unit/test_val_03.py
- [ ] [VAL-04] Implementar registro de validadores customizados — ler backlog/harness-implementation/epics/06-validation/VAL-04.md (depende: FND-04)
      arquivos: harness/src/harness/validators/registry.py, harness/tests/unit/test_val_04.py
- [ ] [ORC-01] Implementar máquina de estados — ler backlog/harness-implementation/epics/07-orchestration/ORC-01.md (depende: FND-04)
      arquivos: harness/src/harness/orchestration/state_machine.py, harness/tests/unit/test_orc_01.py
- [ ] [ORC-02] Implementar política de retries e orçamento de execução — ler backlog/harness-implementation/epics/07-orchestration/ORC-02.md (depende: FND-04)
      arquivos: harness/src/harness/orchestration/retry.py, harness/tests/unit/test_orc_02.py
- [ ] [ORC-03] Implementar interface do Decision Engine — ler backlog/harness-implementation/epics/07-orchestration/ORC-03.md (depende: FND-04)
      arquivos: harness/src/harness/orchestration/decision_engine.py, harness/tests/unit/test_orc_03.py
- [ ] [QLT-01] Implementar logs estruturados e correlation ID — ler backlog/harness-implementation/epics/08-quality/QLT-01.md (depende: FND-04)
      arquivos: harness/src/harness/telemetry/logging.py, harness/tests/unit/test_qlt_01.py
- [ ] [QLT-02] Implementar métricas de execução e consumo — ler backlog/harness-implementation/epics/08-quality/QLT-02.md (depende: FND-04)
      arquivos: harness/src/harness/telemetry/metrics.py, harness/tests/unit/test_qlt_02.py
- [x] [FRT-05] Implementar timeout, cancelamento e classificação de falhas — ler backlog/harness-implementation/epics/02-frontier/FRT-05.md (depende: FRT-01, FRT-04)
      arquivos: harness/src/harness/frontier/failures.py, harness/tests/unit/test_frt_05.py
- [x] [HWD-04] Implementar resolução de tiers de hardware — ler backlog/harness-implementation/epics/03-hardware/HWD-04.md (depende: HWD-01, HWD-02, HWD-03)
      arquivos: harness/src/harness/models/tiers.py, harness/src/harness/hardware/discovery.py, harness/tests/unit/test_hwd_04.py
- [x] [RTM-04] Criar registro unificado de modelos disponíveis — ler backlog/harness-implementation/epics/04-runtimes/RTM-04.md (depende: RTM-01, RTM-02, RTM-03)
      arquivos: harness/src/harness/runtimes/registry.py, harness/tests/unit/test_rtm_04.py
- [x] [EXC-02] Implementar minimização de contexto e proteção de dados sensíveis — ler backlog/harness-implementation/epics/05-execution/EXC-02.md (depende: EXC-01)
      arquivos: harness/src/harness/execution/minimize.py, harness/tests/unit/test_exc_02.py
- [ ] [ORC-04] Implementar execute_harness() — ler backlog/harness-implementation/epics/07-orchestration/ORC-04.md (depende: FND-04, ORC-01, ORC-02, ORC-03)
      arquivos: harness/src/harness/orchestration/harness.py, harness/tests/unit/test_orc_04.py
- [x] [FRT-02] Implementar adapter Claude CLI — ler backlog/harness-implementation/epics/02-frontier/FRT-02.md (depende: FRT-01, FRT-04, FRT-05)
      arquivos: harness/src/harness/frontier/claude.py, harness/tests/unit/test_frt_02.py
- [x] [FRT-03] Implementar adapter Codex CLI — ler backlog/harness-implementation/epics/02-frontier/FRT-03.md (depende: FRT-01, FRT-04, FRT-05)
      arquivos: harness/src/harness/frontier/codex.py, harness/tests/unit/test_frt_03.py
- [x] [HWD-05] Implementar cache e atualização do inventário — ler backlog/harness-implementation/epics/03-hardware/HWD-05.md (depende: HWD-04)
      arquivos: harness/src/harness/hardware/cache.py, harness/tests/unit/test_hwd_05.py
- [x] [RTM-06] Implementar diagnóstico de provisionamento — ler backlog/harness-implementation/epics/04-runtimes/RTM-06.md (depende: RTM-04)
      arquivos: harness/src/harness/runtimes/provisioning.py, harness/tests/unit/test_rtm_06.py
- [x] [EXC-03] Implementar executor local independente de runtime — ler backlog/harness-implementation/epics/05-execution/EXC-03.md (depende: FND-04, EXC-01, EXC-02, EXC-04)
      arquivos: harness/src/harness/execution/local.py, harness/tests/unit/test_exc_03.py
- [x] [RTM-05] Implementar seleção por recursos e capacidades — ler backlog/harness-implementation/epics/04-runtimes/RTM-05.md (depende: HWD-04, HWD-05, RTM-04)
      arquivos: harness/src/harness/models/resolver.py, harness/src/harness/models/reservations.py, harness/tests/unit/test_rtm_05.py
- [ ] [EXC-05] Implementar limites de execução e isolamento — ler backlog/harness-implementation/epics/05-execution/EXC-05.md (depende: EXC-03)
      arquivos: harness/src/harness/execution/isolation.py, harness/tests/unit/test_exc_05.py
- [ ] [VAL-05] Implementar validação por schemas e testes isolados — ler backlog/harness-implementation/epics/06-validation/VAL-05.md (depende: VAL-04, EXC-05)
      arquivos: harness/src/harness/validators/functional.py, harness/tests/unit/test_val_05.py
- [ ] [ORC-05] Implementar integração com orquestrador externo — ler backlog/harness-implementation/epics/07-orchestration/ORC-05.md (depende: ORC-04, FRT-02, FRT-03, HWD-05, RTM-05, RTM-06, EXC-05, VAL-01, VAL-02, VAL-03, VAL-05, QLT-01, QLT-02)
      arquivos: harness/src/harness/integration/**, harness/examples/**, harness/tests/unit/test_orc_05.py
- [ ] [QLT-03] Criar testes de contrato, integração e E2E — ler backlog/harness-implementation/epics/08-quality/QLT-03.md (depende: ORC-05)
      arquivos: harness/tests/contracts/test_contracts.py, harness/tests/integration/test_flows.py, harness/tests/e2e/test_real_runtimes.py, harness/tests/fixtures/**, harness/tests/unit/test_qlt_03.py
- [ ] [QLT-04] Implementar CI, documentação e empacotamento final — ler backlog/harness-implementation/epics/08-quality/QLT-04.md (depende: QLT-03)
      arquivos: harness/pyproject.toml, harness/README.md, harness/docs/**, harness/.github/workflows/**, harness/tests/unit/test_qlt_04.py
