# Prompt de início — qualquer harness com edição e terminal

Copie o texto abaixo para o harness aberto na raiz deste repositório. Ele pode usar subagentes ou trabalhar sozinho; não precisa usar o Alfred como provedor de IA.

---

Assuma a coordenação da execução do TASKS.md deste repositório até concluir seus 40 itens, respeitando dependências, critérios de aceite e limites do ambiente. Leia AGENTS.md, .agents/README.md, docs/BACKLOG-INTEGRATION.md e docs/ARQUITETURA-HARNESS.md. As definições dos agentes estão em .agents/roles/. Use esses papéis como subagentes se seu harness permitir; caso contrário, assuma cada papel sequencialmente. Não dependa de recursos exclusivos de um fornecedor.

Execute `./executar-backlog.sh iniciar` na raiz do repositório. Na primeira chamada ele prepara um clone isolado; nas seguintes retoma a execução. Entre no diretório indicado na saída e permaneça nele para implementar. Leia o prompt específico da tarefa ativa emitido pelo comando; se precisar recuperá-lo, use `./executar-backlog.sh prompt` dentro do clone. Consulte o checkpoint de retomada.

Implemente somente a tarefa ativa e os arquivos de seu ownership. Rode testes específicos e suite completa, revise todos os critérios de aceite, crie um commit e execute `./executar-backlog.sh concluir ID --accept-reviewed`. Esse parâmetro significa que você efetivamente revisou os critérios semânticos, não apenas viu testes verdes. Não marque TASKS.md como concluído manualmente. Se o gate falhar, corrija e repita na mesma tarefa. Após concluir, execute iniciar novamente, assuma o papel correspondente e continue até 40/40, sem encerrar apenas com um plano.

Use uma sessão nova por tarefa quando disponível. Nunca execute dois implementadores simultâneos no mesmo clone. Revisão somente leitura pode ser independente. Se houver limite de contexto/tempo ou dependência externa, registre `./executar-backlog.sh pausar ID --reason 'fatos, mudança realizada e condição de retomada'`, preserve a tarefa ativa e informe a pendência concreta. Na próxima sessão, iniciar recupera a tarefa e seu checkpoint. Não declarar sucesso sem evidência.

A precedência obrigatória é: falhas técnicas recuperáveis podem usar fallback autorizado; recusa do provedor exige escolha explícita do usuário para consultar outra IA; bloqueios aplicáveis do produto não são removidos por essa escolha. Consulte docs/REFUSAL-USER-CHOICE.md para detecção hard/soft/semântica, consentimento e budgets. Não remover permissões/constraints na adaptação de contexto. Siga os contratos do pacote mesmo onde a arquitetura histórica sugerir fallback sem distinguir motivo.

O mandato inclui implementação local, testes e commits no clone isolado. Não inclui deploy, push, mudança de credenciais, instalação de serviços ou download automático de pesos. Preserve a ponte Alfred existente. Estas 40 tarefas implementam o módulo Python integrável; não prometem construir todo o Alfred Go/Wails. Ao final, entregue branch/SHA, 40/40, resultados dos testes, artefatos, limitações e instruções de revisão/integração, sem fazer merge ou deploy automaticamente.

Revisão vigente de recusas: ler docs/REFUSAL-USER-CHOICE.md (contrato 1.1). A regra é uniforme entre provedores e países; detecção de recusa não julga a legitimidade da pergunta.
