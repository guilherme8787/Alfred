# EXC-02 — Implementar minimização de contexto e proteção de dados sensíveis

Épico: 05-execution. Estado inicial: pending. Contrato: 1.1.

## Objetivo e entrega
Allowlist de entradas, limites de tamanho e remoção de segredos; preservar constraints e proveniência; nunca apagar decisão de política para reclassificar tarefa.

## Dependências e entradas
Dependências integradas: EXC-01.
Ler ../../CONTRACTS.md, ../../ARCHITECTURE.md, ../../ALFRED.md e os contratos das dependências. Nesta raiz de tarefa, ../../ resolve a raiz do pacote. Entradas externas e saídas de modelos são dados não confiáveis.

## Arquivos sob responsabilidade
Caminhos relativos ao módulo `harness/` no clone de implementação:
- `src/harness/execution/minimize.py`
- `tests/unit/test_exc_02.py`
Não alterar arquivos de outro proprietário; se necessário, registrar dependência/decisão e serializar a mudança. Arquivos de teste adicionais desta tarefa devem permanecer no arquivo listado ou ser previamente incluídos no manifesto.

## Contratos de entrada e saída
Usar os records e Protocols de CONTRACTS.md, sem criar tipos homônimos incompatíveis. Produzir Allowlist de entradas, limites de tamanho e remoção de segredos
Erros retornam ErrorInfo e ValidationReport quando aplicável; exceções não podem perder cancelamento, deadline ou sinal de política. Injetar relógio, processo, HTTP e callbacks para testes determinísticos.

## Critérios de aceite
- Allowlist de entradas, limites de tamanho e remoção de segredos; preservar constraints e proveniência; nunca apagar decisão de política para reclassificar tarefa.
- Todos os cenários de teste desta tarefa aprovados, com evidência e commit.
- Contratos v1 e regra de política preservados.
- Não há chamada a provedor real, download ou dependência de GPU na suite padrão.
- Recusa explícita ou provável nunca dispara fallback automático; aplicar REFUSAL_USER_CHOICE.md para escolha explícita, distinguindo recusa do provedor de bloqueio aplicável do produto.

## Testes obrigatórios
- Canários de segredo ausentes no payload/log
- constraints presentes
- instrução maliciosa em arquivo tratada como dado
- bloqueio não sanitizado em autorização.

Comando, no módulo de implementação (o arquivo de teste deve existir e conter casos):
```bash
python3 -m unittest discover -s tests/unit -p test_exc_02.py -v
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q src
git diff --check
```
Para imports durante desenvolvimento: instalar o pacote ou definir PYTHONPATH=src; o executor auxiliar define esse caminho. Verificação sintática não prova correção funcional.

## Paralelização
Pode executar com dependências concluídas e sem sobreposição de ownership. Mocks permitem implementação independente; integração real só em ORC-05/QLT-03. FND-01 e QLT-04 compartilham pyproject.toml em momentos distintos do DAG.

## Commit e integração
Branch `esteira/<execucao>/EXC-02` a partir da ponta integrada; commit `feat(exc-02): <entrega objetiva>`. Não incluir credenciais, caches, venv ou logs brutos. Integrador serial executa suite completa após merge; falha não marca done. Registrar SHA base/final, comando, código de saída e resumo de evidência.

## Definition of Done
Implementação e testes específicos completos; suite passa; diff revisado; contrato preservado; commit existente; integração verificada. Somente executor/integrador marca `[x]`. Bloqueio operacional fica em espera com condição de retomada; não declarar teste real aprovado se foi pulado.

## Revisão 1.1 — escolha após recusa
Ler ../../REFUSAL_USER_CHOICE.md.

Preservar restrições e proveniência; não produzir prompt de evasão; testar pergunta política benigna e canários de segredo.

O teste específico desta tarefa deve cobrir estes cenários; decisão explícita não remove bloqueios aplicáveis do produto.
