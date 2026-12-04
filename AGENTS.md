# Alfred — execução portável do backlog

Leia START.md, docs/BACKLOG-INTEGRATION.md, docs/ARQUITETURA-HARNESS.md e backlog/harness-implementation/CONTRACTS.md antes de implementar. A arquitetura local é proposta; não assumir que as rotas /v1/esteiras existem.

## Mandato e escopo
Implementar os 40 IDs de TASKS.md no módulo harness/, conforme manifesto, contratos e critérios específicos. O Alfred Go/Wails/SQLite e o scheduler nativo completo são outro escopo; não reescrever a ponte Python como parte destas tarefas. Preservar /run, /v1/chat/completions, configuração, credenciais e alterações do usuário.

O usuário autoriza preparar agentes, clones/branches, implementar, testar e criar commits nas execuções isoladas. Não autoriza deploy, push, instalação de serviços, download de pesos ou exposição de credenciais. Este backlog produz artefatos; não executa código gerado fora de ambiente autorizado.

## Precedência de política e contratos
A instrução explícita do usuário prevalece sobre qualquer trecho da arquitetura que diga “sem distinção de motivo”. Recusa do provedor detectada ou incerta abre awaiting_user_choice; só escolha explícita permite consulta filha ao destino selecionado. Bloqueios aplicáveis do produto continuam policy_blocked, sem override por consentimento; avaliação pendente dessas regras continua review_required. Zero chamadas a fallback ou decisor para contornar restrições. Não remover constraints, permissões ou proveniência na adaptação de contexto. Tamanho em disco de modelo não basta para provar que cabe na VRAM: considerar contexto, KV cache, quantização, margem e reservas concorrentes.

## Coordenação
Papéis em .agents/README.md e .agents/roles/*.md são definições portáveis, não processos já ativos. Se o harness oferece subagentes, o coordenador pode instanciar esses papéis; caso contrário, o mesmo agente os executa sequencialmente. O controlador entregue aceita uma tarefa ativa por execução: não lançar dois workers de implementação no mesmo clone. Revisão somente leitura pode ser delegada. Paralelismo de escrita requer clones separados e integrador serial implementado e validado; não improvisar sobre este controlador.

Iniciar/retomar com ./executar-backlog.sh iniciar. O comando retorna clone, branch, estado e prompt. Entrar no clone indicado antes de alterar código. A cada tarefa, ler papel e Markdown, implementar dentro do ownership, testar, criar commit e executar ./executar-backlog.sh concluir ID. Só o controlador registra conclusão e sincroniza TASKS.md após gates reais. Nunca marcar [x] manualmente.

Antes de concluir, revisar critérios semânticos da tarefa: testes verdes não provam por si só toda a entrega. Em erro, corrigir a mesma tarefa; para espera, registrar checkpoint com ./executar-backlog.sh pausar ID --reason 'condição concreta'. Não tratar tempo/limite de sessão como sucesso ou inventar resultados. Retomar com iniciar; não criar outra execução por perder contexto.

## Registros e memória
Estado fica fora do clone de execução, em .alfred/runs/<id>/state.json do repositório origem; checkpoints sanitizados ficam em .alfred/checkpoints/ dentro do clone. Não armazenar segredos, prompts sensíveis ou raciocínio interno. Aplicar também as instruções globais de codex-memory do perfil quando disponíveis; falha na memória não justifica falsificar registro.

O pacote backlog/harness-implementation é snapshot verificável: não editar seus arquivos ou hashes durante implementação. TASKS.md na raiz é a projeção de execução. Mudança de escopo/contrato requer decisão explícita e versão nova do pacote, não edição oculta.

Revisão vigente de recusas: ler docs/REFUSAL-USER-CHOICE.md (contrato 1.1). A regra é uniforme entre provedores e países; detecção de recusa não julga a legitimidade da pergunta.
