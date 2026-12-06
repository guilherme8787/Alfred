# Alfred — instruções para agentes que trabalham neste repositório

Leia `docs/brief-fase-s.md` (escopo vigente, sobre `docs/brief-novo-projeto.md`), `docs/arquitetura.md`
(invariantes e regimes Livre/Equilibrado/Protegido) e `docs/decisoes-execucao.md` (decisões já tomadas)
antes de alterar código.

## Estrutura
- `backend/` — API local em Python (só biblioteca padrão): `alfred.py`, `alfred_harness.py`,
  `alfred_config.py`, `alfred_eventos.py` e `esteiras/`.
- `harness/` — pacote do harness (`harness/src`, testes em `harness/tests`).
- `app/` — Electron (React + Vite + TypeScript), sidecar PyInstaller e smoke T10/T11.
- `tests/` — testes do backend (`python3 -m unittest discover -s tests -p 'teste_*.py'`).
- `docs/` — só documentos do projeto atual.

## Regras
- Licença: Apache-2.0 (`LICENSE`, `NOTICE`); não trocar nem incluir dependência distribuída incompatível com ela.
- Nunca instalar modelo, runtime, imagem ou dependência de sistema automaticamente.
- Nunca versionar segredo, banco SQLite, backup ou configuração local.
- Não apagar testes de segurança, idempotência, orçamento ou sandbox; a suíte existente é baseline.
- O token nunca chega ao renderer; o isolamento do sandbox nunca afrouxa (o sandbox é opcional fora do
  regime Protegido, mas quando roda é sempre sem rede, sem privilégio e sem socket).
- Não reescrever histórico git; nunca tocar o upstream.
- Decisões menores vão para `docs/decisoes-execucao.md`.
