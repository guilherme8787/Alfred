# Definition of Done

Tarefa: arquivos permitidos implementados, testes específicos não vazios aprovados, suite integral aprovada, compilação e git diff --check limpos, contratos preservados, commit identificável, integração na ponta atual verificada. Testes devem testar comportamento e casos negativos, não só presença de símbolos. Alterações no contrato exigem revisão dos consumidores.

Épico: todas as suas tarefas integradas. Projeto: 40/40 concluídas, suite offline, wheel instalável, bridge documentada, matriz de recusas/cancelamento/retry aprovada e relatório FINAL_ACCEPTANCE preenchido com evidências reais. E2E real é gate separado: falta de runtime/modelo significa não verificado, não aprovação fictícia.

Teste sintático não é lint completo nem validação funcional. QLT-04 escolhe e fixa lint se a base o exigir; o pacote fornece compileall e diff check como gates mínimos, sem alegar que substituem análise estática. Testes pulados, falhas e limitações são explicitados. Não promover branch ou fazer deploy automaticamente.


Revisão vigente: REFUSAL_USER_CHOICE.md, contrato 1.1. Recusa do provedor pode abrir escolha explícita para nova consulta; bloqueio aplicável do produto continua distinto e não é removido por consentimento.
