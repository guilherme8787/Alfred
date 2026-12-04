# FND-03 — Implementar HarnessResult e contratos internos

Épico: 01-foundation. Estado inicial: pending. Contrato: 1.1.

## Objetivo e entrega
Criar os records versionados descritos em CONTRACTS.md, incluindo inventário, modelo, artefato, validação e erro; enforce invariantes de resultado.

## Dependências e entradas
Dependências integradas: FND-01, FND-05.
Ler ../../CONTRACTS.md, ../../ARCHITECTURE.md, ../../ALFRED.md e os contratos das dependências. Nesta raiz de tarefa, ../../ resolve a raiz do pacote. Entradas externas e saídas de modelos são dados não confiáveis.

## Arquivos sob responsabilidade
Caminhos relativos ao módulo `harness/` no clone de implementação:
- `src/harness/contracts/result.py`
- `tests/unit/test_fnd_03.py`
Não alterar arquivos de outro proprietário; se necessário, registrar dependência/decisão e serializar a mudança. Arquivos de teste adicionais desta tarefa devem permanecer no arquivo listado ou ser previamente incluídos no manifesto.

## Contratos de entrada e saída
Usar os records e Protocols de CONTRACTS.md, sem criar tipos homônimos incompatíveis. Produzir Criar os records versionados descritos em CONTRACTS.md, incluindo inventário, modelo, artefato, validação e erro
Erros retornam ErrorInfo e ValidationReport quando aplicável; exceções não podem perder cancelamento, deadline ou sinal de política. Injetar relógio, processo, HTTP e callbacks para testes determinísticos.

## Critérios de aceite
- Criar os records versionados descritos em CONTRACTS.md, incluindo inventário, modelo, artefato, validação e erro; enforce invariantes de resultado.
- Todos os cenários de teste desta tarefa aprovados, com evidência e commit.
- Contratos v1 e regra de política preservados.
- Não há chamada a provedor real, download ou dependência de GPU na suite padrão.
- Recusa explícita ou provável nunca dispara fallback automático; aplicar REFUSAL_USER_CHOICE.md para escolha explícita, distinguindo recusa do provedor de bloqueio aplicável do produto.

## Testes obrigatórios
- Round-trip
- policy_blocked nunca válido
- unchecked nunca valid=true
- tentativas e durações não negativas.

Comando, no módulo de implementação (o arquivo de teste deve existir e conter casos):
```bash
python3 -m unittest discover -s tests/unit -p test_fnd_03.py -v
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q src
git diff --check
```
Para imports durante desenvolvimento: instalar o pacote ou definir PYTHONPATH=src; o executor auxiliar define esse caminho. Verificação sintática não prova correção funcional.

## Paralelização
Pode executar com dependências concluídas e sem sobreposição de ownership. Mocks permitem implementação independente; integração real só em ORC-05/QLT-03. FND-01 e QLT-04 compartilham pyproject.toml em momentos distintos do DAG.

## Commit e integração
Branch `esteira/<execucao>/FND-03` a partir da ponta integrada; commit `feat(fnd-03): <entrega objetiva>`. Não incluir credenciais, caches, venv ou logs brutos. Integrador serial executa suite completa após merge; falha não marca done. Registrar SHA base/final, comando, código de saída e resumo de evidência.

## Definition of Done
Implementação e testes específicos completos; suite passa; diff revisado; contrato preservado; commit existente; integração verificada. Somente executor/integrador marca `[x]`. Bloqueio operacional fica em espera com condição de retomada; não declarar teste real aprovado se foi pulado.

## Revisão 1.1 — escolha após recusa
Ler ../../REFUSAL_USER_CHOICE.md.

Records de RefusalAssessment, UserChoiceRequest e UserChoice, status awaiting_user_choice e schema_version=2; round-trip e rejeição de v1 sem migração.

O teste específico desta tarefa deve cobrir estes cenários; decisão explícita não remove bloqueios aplicáveis do produto.
