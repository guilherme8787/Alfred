# Agentes do backlog

Definições independentes de fornecedor e de formato de configuração proprietário. O harness lê cada papel como instrução de subagente ou o agente principal assume o papel. Nenhum SDK, modelo ou CLI específico é exigido.

| Agente | IDs | Definição |
|---|---|---|
| Coordenador | seleção/DAG/retomada | roles/coordenador.md |
| Fundação | FND-01 a FND-05 | roles/foundation.md |
| Frontier | FRT-01 a FRT-05 | roles/frontier.md |
| Hardware | HWD-01 a HWD-05 | roles/hardware.md |
| Runtimes | RTM-01 a RTM-06 | roles/runtimes.md |
| Execução | EXC-01 a EXC-05 | roles/execution.md |
| Validação | VAL-01 a VAL-05 | roles/validation.md |
| Orquestração | ORC-01 a ORC-05 | roles/orchestration.md |
| Qualidade | QLT-01 a QLT-04 | roles/quality.md |
| Integrador/revisor | revisão dos gates e entrega final | roles/integrador.md |

O proprietário real é o ownership da tarefa no manifesto, não todo o diretório do épico. O prompt produzido pelo controlador inclui o papel responsável. Criar nova sessão por tarefa, repassando apenas prompt, checkpoint e estado necessário. O integrador não conta como segundo implementador concorrente. Não chamar modelo ou gastar tokens só para manter papéis ociosos.
