# Alfred — instruções para agentes que trabalham neste repositório

Leia `docs/brief-novo-projeto.md` (escopo vigente), `docs/arquitetura.md` (invariantes) e
`docs/decisoes-execucao.md` (decisões já tomadas) antes de alterar código.

## Estrutura
- `backend/` — API local em Python (só biblioteca padrão): `alfred.py`, `alfred_harness.py`,
  `alfred_config.py`, `alfred_eventos.py` e `esteiras/`.
- `harness/` — pacote do harness (`harness/src`, testes em `harness/tests`).
- `app/` — Electron (React + Vite + TypeScript), sidecar PyInstaller e smoke T10/T11.
- `tests/` — testes do backend (`python3 -m unittest discover -s tests -p 'teste_*.py'`).
- `docs/` — só documentos do projeto atual.

## Regras
- Nunca criar arquivo LICENSE (decisão pendente do operador).
- Nunca instalar modelo, runtime, imagem ou dependência de sistema automaticamente.
- Nunca versionar segredo, banco SQLite, backup ou configuração local.
- Não apagar testes de segurança, idempotência, orçamento ou sandbox; a suíte existente é baseline.
- O token nunca chega ao renderer; o isolamento do sandbox nunca afrouxa.
- Não reescrever histórico git; nunca tocar o upstream.
- Decisões menores vão para `docs/decisoes-execucao.md`.
