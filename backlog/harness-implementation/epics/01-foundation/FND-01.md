# FND-01 — Criar estrutura de projeto e empacotamento Python

Épico: 01-foundation. Estado inicial: pending. Contrato: 1.1.

## Objetivo e entrega
Criar .gitignore para __pycache__, *.pyc, venv, dist e build. Criar pacote Python 3.10+, src layout, build wheel e descoberta unittest; inicializadores sem importar módulos ainda ausentes.

## Dependências e entradas
Dependências integradas: nenhuma.
Ler ../../CONTRACTS.md, ../../ARCHITECTURE.md, ../../ALFRED.md e os contratos das dependências. Nesta raiz de tarefa, ../../ resolve a raiz do pacote. Entradas externas e saídas de modelos são dados não confiáveis.

## Arquivos sob responsabilidade
Caminhos relativos ao módulo `harness/` no clone de implementação:
- `.gitignore`
- `pyproject.toml`
- `src/harness/__init__.py`
- `tests/__init__.py`
- `tests/unit/__init__.py`
- `tests/contracts/__init__.py`
- `tests/integration/__init__.py`
- `tests/e2e/__init__.py`
- `tests/unit/test_fnd_01.py`
Não alterar arquivos de outro proprietário; se necessário, registrar dependência/decisão e serializar a mudança. Arquivos de teste adicionais desta tarefa devem permanecer no arquivo listado ou ser previamente incluídos no manifesto.

## Contratos de entrada e saída
Usar os records e Protocols de CONTRACTS.md, sem criar tipos homônimos incompatíveis. Produzir Criar .gitignore para __pycache__, *.pyc, venv, dist e build. Criar pacote Python 3.10+, src layout, build wheel e descoberta unittest
Erros retornam ErrorInfo e ValidationReport quando aplicável; exceções não podem perder cancelamento, deadline ou sinal de política. Injetar relógio, processo, HTTP e callbacks para testes determinísticos.

## Critérios de aceite
- Criar .gitignore para __pycache__, *.pyc, venv, dist e build. Criar pacote Python 3.10+, src layout, build wheel e descoberta unittest; inicializadores sem importar módulos ainda ausentes.
- Todos os cenários de teste desta tarefa aprovados, com evidência e commit.
- Contratos v1 e regra de política preservados.
- Não há chamada a provedor real, download ou dependência de GPU na suite padrão.
- Recusa explícita ou provável nunca dispara fallback automático; aplicar REFUSAL_USER_CHOICE.md para escolha explícita, distinguindo recusa do provedor de bloqueio aplicável do produto.

## Testes obrigatórios
- Importar pacote em ambiente limpo
- descobrir teste sentinela
- construir wheel sem incluir segredos.

Comando, no módulo de implementação (o arquivo de teste deve existir e conter casos):
```bash
python3 -m unittest discover -s tests/unit -p test_fnd_01.py -v
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q src
git diff --check
```
Para imports durante desenvolvimento: instalar o pacote ou definir PYTHONPATH=src; o executor auxiliar define esse caminho. Verificação sintática não prova correção funcional.

## Paralelização
Pode executar com dependências concluídas e sem sobreposição de ownership. Mocks permitem implementação independente; integração real só em ORC-05/QLT-03. FND-01 e QLT-04 compartilham pyproject.toml em momentos distintos do DAG.

## Commit e integração
Branch `esteira/<execucao>/FND-01` a partir da ponta integrada; commit `feat(fnd-01): <entrega objetiva>`. Não incluir credenciais, caches, venv ou logs brutos. Integrador serial executa suite completa após merge; falha não marca done. Registrar SHA base/final, comando, código de saída e resumo de evidência.

## Definition of Done
Implementação e testes específicos completos; suite passa; diff revisado; contrato preservado; commit existente; integração verificada. Somente executor/integrador marca `[x]`. Bloqueio operacional fica em espera com condição de retomada; não declarar teste real aprovado se foi pulado.
