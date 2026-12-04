# Compatibilidade e mandato Alfred

## Capacidade constatada
O Alfred inspecionado é ponte de geração, sem ferramentas de escrita. Não há parser de backlog, scheduler ou /v1/esteiras implementados. POST /v1/chat/completions não é execução de tarefa de desenvolvimento. Não desligar o isolamento da ponte para fingir compatibilidade.

## Contrato previsto pela proposta local
TASKS.md usa `- [ ] [ID] título (depende: ID, ID)` e linha `arquivos:`; `[x]` somente após verificação e integração, `[?]` espera, `[!]` tentativas esgotadas, `[~]` dependência bloqueada. Checklists dentro de fences não são tarefas. Usar clones locais e containers por tarefa; branches esteira/<id>/<T>; um integrador serial. Planejador que inferir dependências além das declaradas precisa do fluxo de aprovação de grafo previsto na proposta. O backlog já fornece dependências explícitas.

Ao integrar a uma versão futura, verificar seu parser e schema de API reais; não há payload HTTP de esteira verificado nesta entrega. Importar tarefas, carregar contexto comum e o Markdown específico a cada sessão. As rotas da proposta não são comandos executáveis hoje.

## Caminho executável com as ferramentas atuais
`tools/backlog.py` é um controlador sequencial externo, sem acesso a modelos. Um agente de desenvolvimento com edição e terminal executa o prompt emitido por ele. O Alfred atual pode auxiliar com texto, mas não substitui esse executor. Se só existir a ponte Alfred, a execução integral depende da implementação do harness de esteiras, fora deste backlog. Esta limitação não impede a leitura ou validação do ZIP.

Mandato sugerido: editar somente módulo harness/ em clone dedicado; testes locais; sem produção, deploy, download de pesos, instalação de serviço ou envio de mensagens. Limites por sessão e custo são definidos pelo operador do executor, pois a ponte não impõe o ciclo inteiro. Default para código a implementar: timeout 120s, budget global 300s, max_retries=2, máximo de chamadas 5, geração sem ferramentas. Nenhum pressuposto sobre credenciais.

## Saídas e checkpoint
Mapear validated a verificação real; technical_decision/experiment_required/resume_later mantêm pendente com checkpoint; client_decision_required/approval_wait/operational_wait deixam em espera. Essas são convenções da proposta, não funções disponíveis na ponte. O auxiliar serial oferece claim, prompt, complete e retry; esperas são mantidas no checkpoint externo e a tarefa ativa não é marcada concluída.

Checkpoint por tarefa: objetivo, base SHA, fatos/fontes, arquivos, testes/códigos de saída, decisão, alteração material desde última tentativa e condição de retomada; sem raciocínio interno ou segredos. A recusa do provedor não autoriza troca automática. A escolha explícita permite nova consulta conforme REFUSAL_USER_CHOICE.md, sem apagar bloqueios aplicáveis ou delegar consentimento ao decisor técnico.


Revisão vigente: REFUSAL_USER_CHOICE.md, contrato 1.1. Recusa do provedor pode abrir escolha explícita para nova consulta; bloqueio aplicável do produto continua distinto e não é removido por consentimento.
