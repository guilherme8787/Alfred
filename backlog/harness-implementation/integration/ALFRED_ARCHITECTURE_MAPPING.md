# Correspondência com ARQUITETURA-HARNESS.md

Referência integral: [snapshot local](../references/ARQUITETURA-HARNESS.md), capturado em 2026-12-04; hash idêntico ao registrado em INSPECTION.json. É uma proposta arquitetural, não prova de funcionalidades disponíveis. Em caso de conflito, vale o pedido atual: sem fallback para contornar política.

| Seção da proposta Alfred | Aplicação neste backlog | Limite |
|---|---|---|
| Decisões de base: Go, Wails, SQLite | ORC-05 oferece bridge JSON para um futuro chamador Go | Não reescreve Alfred nem cria UI/SQLite |
| Dois loops | Sessão nova por tarefa com checkpoint; retries do módulo separados do scheduler | Auxiliar fornecido controla só o ciclo externo serial |
| Loop interno e concluir | Critérios objetivos e verificação externa antes de done | Ferramenta concluir pertence ao futuro Alfred |
| Sandbox | EXC-05/VAL-05: executor isolado, limites e fail closed para artefatos | Sem socket Docker, privileged, host network/pid ou raiz do host |
| Rede e segredos | Rede de sandbox desligada por padrão; mudança explícita registrada; credenciais fora | Não montar login de CLI dentro de container de agente root |
| Aprovação e mandato | Escopo/ownership explícitos; executar o autorizado; esperas não bloqueiam ramos independentes | Nada neste pacote solicita aprovação adicional para montar o ZIP |
| Decisor técnico | ORC-03 é hook do chamador, não outro agente por padrão | Escalação nunca ignora bloqueio de política |
| Saídas do decisor | ALFRED.md descreve as sete saídas e estados | Auxiliar mínimo não implementa a caixa de decisões |
| Tentativa e checkpoint | Retry exige motivo/material change; estado externo durável | Logs e notas sem raciocínio interno/segredos |
| Encaminhamentos | Checkpoint com pergunta, fatos, opções/impactos, recomendação e dependentes | IDs/deduplicação e canal externo pertencem ao Alfred futuro |
| Arquivo de tarefas | TASKS.md usa ID, depende e arquivos, em ordem topológica | Importador real deve ser verificado na versão de execução |
| Esteira paralela | Clones isolados, branch por tarefa, locks de ownership, integrador serial | Auxiliar deste pacote é estritamente sequencial |
| Verificação e integração | Teste específico + suite completa após merge; só integrador marca done | Revisão semântica continua necessária |
| API e tela | Não altera /run e /v1/chat/completions | /v1/esteiras e SSE de esteiras são proposta |
| Ordem de construção | Implementar módulo Python como componente independente | Construção do Alfred Go é backlog separado |

A proposta permite Alfred sem sandbox. Este módulo exige sandbox para executar artefatos em validadores funcionais; sem ele, devolve indisponibilidade em vez de executar código gerado no host. Parsing de JSON/Python e bash -n continuam validações sintáticas sem execução do artefato.
