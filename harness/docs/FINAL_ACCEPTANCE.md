# Aceite final — relatório preenchido

- **Execução/branch/base**: `20261204T202646199289Z` / `esteira/20261204T202646199289Z` / base `89a4b7d`.
  SHA final: o do commit de bookkeeping de QLT-04 (ver `git log` da branch).
- **Tarefas integradas**: 40/40 após o gate de QLT-04 (tabela em `EVIDENCE.md`).
- **Suite offline**: `python3 -m unittest discover -s tests -p 'test_*.py'` — 0 falhas; únicos skips
  são os 2 testes E2E opt-in. `compileall -q src` e `git diff --check` limpos em todos os gates.
- **Matriz política/ambiguidade**: local_calls=0 e decision_calls=0 provados por spies em
  `test_flows.py` (`zero_alternative`) e `test_orc_04.py`.
- **Wheel/sdist + smoke de instalação**: `test_qlt_04.py` constrói wheel e sdist offline, instala a
  wheel em venv temporário, importa a API e executa o console script `harness-bridge`.
- **CLI/runtime/modelo/hardware reais**: Ollama local, `dolphin-mistral:latest` Q4_0, RTX 4060 Ti 8 GB — aprovado.
- **Testes reais pulados**: Claude/Codex CLI (envio externo exige opt-in), LM Studio, vLLM, sandbox de container.
- **Compatibilidade Alfred**: `alfred.py`, `/run` e `/v1/chat/completions` inalterados (gate de ownership e `test_orc_05`).
- **Limitações e próximos passos**: `LIMITATIONS.md`.
- **Revisão do diff e integração**: pendente de revisão humana; nenhum merge, push ou deploy foi feito.
