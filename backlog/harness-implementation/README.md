# Backlog executável — Harness Python / Alfred

Pacote de planejamento, não implementação do harness. Contém exatamente 8 épicos e 40 tarefas da conversa original, com contratos v1.1, DAG, testes e critérios de integração.

1. Verifique `SHA256SUMS` e rode `python3 tools/verify_package.py` nesta pasta.
2. Leia `ALFRED.md`: a cópia local do Alfred ainda NÃO executa esteiras. A arquitetura de esteiras é proposta.
3. Prepare um clone isolado do repositório escolhido, com árvore limpa. Implemente o módulo Python em `harness/`. Não portar o Alfred para Go como parte deste backlog.
4. Use `EXECUTION_PLAN.md` e o auxiliar `tools/backlog.py` com um agente de código autorizado. O auxiliar monta prompts, controla dependências e valida entregas; não chama modelos nem implementa código sozinho.
5. Para um Alfred futuro com esteiras implementadas, importe `TASKS.md`, copie este pacote para `backlog/harness-implementation/` e confirme o contrato do importador. Não enviar esteiras às rotas atuais da ponte.

`manifest.yaml` usa sintaxe JSON, subconjunto de YAML 1.2, para permitir leitura sem bibliotecas externas. Ele é a fonte declarativa; TASKS.md é uma projeção para Alfred. Estado real pertence ao executor e nunca ao manifesto imutável.

A verificação entregue prova integridade e consistência do backlog. Testes dos módulos e E2E reais serão implementados/executados pelas tarefas; não foram executados nesta entrega.

Mapa: [contratos](CONTRACTS.md), [arquitetura](ARCHITECTURE.md), [DAG](DEPENDENCIES.md), [execução](EXECUTION_PLAN.md), [aceite](integration/FINAL_ACCEPTANCE.md), [fontes](SOURCES.md).

A proposta local foi incorporada e está incluída em [references/ARQUITETURA-HARNESS.md](references/ARQUITETURA-HARNESS.md), com [mapa de correspondência](integration/ALFRED_ARCHITECTURE_MAPPING.md).


Revisão vigente: REFUSAL_USER_CHOICE.md, contrato 1.1. Recusa do provedor pode abrir escolha explícita para nova consulta; bloqueio aplicável do produto continua distinto e não é removido por consentimento.
