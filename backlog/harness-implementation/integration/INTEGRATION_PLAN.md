# Plano de integração

1. Clone isolado do Alfred/GWOP confirmado; branch esteira/<execucao>; implementar módulo harness/ sem tocar no alfred.py existente. Preservar cópias e arquivos não rastreados do usuário.
2. FND-01 → FND-05 → FND-02/03 → FND-04 estabilizam API. Tests importáveis antes de integrar módulos.
3. Trabalhos elegíveis do DAG usam doubles. Na execução paralela futura, clones por tarefa a partir da ponta integrada, locks por ownership e integrador único. O auxiliar entregue roda somente serial.
4. Antes de merge: testar tarefa no clone e conferir diff/ownership. Após merge: suite completa + compileall + diff check. Só depois done. Falha: preservar evidência, desfazer apenas merge desta tarefa em clone de integração e retentar sobre ponta nova; nunca reset no workspace do usuário.
5. ORC-04 prova máquina via fakes; ORC-05 compõe adapters, bridge versionada e exemplos. Não expor output inválido como tool_result validado.
6. QLT-03 integra todas as implementações com matriz offline; E2E real opt-in e sem instalar modelos. QLT-04 empacota e documenta gaps remanescentes.
7. Revisão final humana do diff e dos resultados antes de incorporar ao branch principal; o backlog não autoriza deploy ou substituição da ponte.

Conflito revela ownership/dependência faltante: atualizar o grafo de execução com motivo, validar ausência de ciclo, reexecutar tarefa afetada. Não editar manifest.yaml de pacote assinado sem regenerar checksum/versionamento; mudanças de execução ficam em cópia versionada no branch.
