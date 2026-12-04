# Execução e retomada

## Preparação
Mantenha este pacote extraído fora do clone que será editado, para preservar hashes. Use um clone dedicado de `/home/guilherme/Documentos/gwop/Alfred` em diretório escolhido pelo operador, com branch `esteira/<execucao>` e árvore limpa. O diretório `harness/` será criado pela FND-01. O auxiliar exige raiz git exata e limpa. Não foi feito clone nem iniciado trabalho de implementação nesta entrega.

## Auxiliar sequencial disponível
A partir da raiz deste pacote; substituir `/caminho/clone` por clone dedicado e `/caminho/estado.json` por arquivo privado externo ao pacote e ao clone:
```bash
python3 tools/verify_package.py
python3 tools/backlog.py ready --state /caminho/estado.json
python3 tools/backlog.py claim FND-01 --repo /caminho/clone --state /caminho/estado.json
python3 tools/backlog.py prompt FND-01 --repo /caminho/clone --state /caminho/estado.json
```
Entregar prompt ao agente autorizado com edição e terminal nesse clone. Ele implementa, testa e commita somente a tarefa ativa. O prompt inclui contratos, arquitetura, instruções e tarefa; não depende da memória do chat. Não tentar delegar edição ao Alfred HTTP atual.

```bash
python3 tools/backlog.py complete FND-01 --repo /caminho/clone --state /caminho/estado.json
python3 tools/backlog.py ready --state /caminho/estado.json
```
`complete` exige mudança commitada na árvore limpa, ancestralidade da base, ownership e teste obrigatório com ao menos um caso; roda teste específico, suite completa, compileall e diff check. Registra resultados resumidos e SHAs no estado externo e só então done. Selecionar o próximo ID elegível e repetir até QLT-04. Não há loops que gastem chamadas automaticamente.

Em erro, corrigir a mesma tarefa e executar complete novamente. Para interromper e retomar, preservar estado e clone; `prompt` reconstrói contexto. `retry ID --reason "mudança material"` registra motivo e devolve tarefa ativa à fila, preservando base e commits para revalidação posterior. Não rebase/merge a tarefa ativa sem reconciliar seu base SHA. Se houver espera operacional ou política, guardar checkpoint e não usar retry como bypass.

## Execução nativa futura
Copiar pacote para `backlog/harness-implementation/` do clone antes do início e commitar esse import separadamente. TASKS.md já tem ordem topológica e paths de ownership relativos ao clone. Configurar verificação por tarefa e suite completa no módulo harness/. Importar pelo mecanismo REAL disponível na versão futura, checando schema; a API da proposta não está implementada. Integrador mantém estado/checkpoints, não altera o manifesto original sem versionar.

## Limites do auxiliar
Sequencial, um executor por arquivo de estado; não usar estado em NFS nem executar comandos concorrentes. Não é sandbox, scheduler de modelos, provedor de credenciais ou substituto de revisão. Comandos de testes executam código confiado do branch local: usar clone/ambiente de desenvolvimento isolado. Evidências provam os gates executados, não equivalência automática a todos os critérios semânticos da tarefa. O integrador precisa revisar critérios específicos antes de complete.
