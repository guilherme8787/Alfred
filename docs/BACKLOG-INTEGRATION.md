# Integração do backlog ao Alfred

Instalação em 2026-12-04. Origem: pacote harness-implementation de 8 épicos/40 tarefas, com hashes e verificadores. O snapshot está em backlog/harness-implementation; a lista de execução está em TASKS.md. O código Alfred existente não foi alterado por esta instalação.

## Arquitetura atual e diferenças
A versão atual de docs/ARQUITETURA-HARNESS.md contém o roteador de provedores, adicionado após o snapshot original do ZIP. O documento do usuário é preservado. Aplicar a arquitetura junto com estas decisões:
- “Sem distinção de motivo” não se aplica a política: recusa do provedor entra em awaiting_user_choice; bloqueios aplicáveis do produto continuam terminais. Consultar outra IA exige decisão explícita por solicitação, conforme docs/REFUSAL-USER-CHOICE.md.
- /api/tags size é informação de armazenamento, não garantia de uso de VRAM. RTM-05 usa footprint, contexto, margem e reserva.
- Adaptação de contexto preserva restrições/permissões; não retirar campos essenciais silenciosamente.
- O roteador futuro em Go consome a bridge ORC-05; estes 40 itens continuam sendo o módulo Python da decomposição original.

## Execução
`./executar-backlog.sh iniciar` cria uma única execução isolada na primeira chamada ou retoma a ativa. Copia somente o HEAD git e arquivos de planejamento explicitamente permitidos; não copia configuração, credenciais ou alterações de código não commitadas. Documentos de arquitetura atuais entram no snapshot inicial da execução. Alterações tracked preexistentes fora do planejamento ficam no repositório origem e devem ser integradas por decisão explícita se necessárias.

O clone é um repositório git real (não worktree), no branch esteira/<id>. O bootstrap cria um commit somente no clone para registrar instruções e planejamento. A execução não modifica a branch de código do repositório origem. O diretório é isolado para arquivos, mas não é sandbox de segurança: usar as restrições de terminal/container do harness escolhido.

Comandos: iniciar, status, prompt [ID], concluir ID, pausar ID --reason TEXTO. Status não cria execução. Iniciar não chama modelo; imprime o prompt para o harness atual assumir o trabalho. Rodar iniciar novamente após cada conclusão seleciona a próxima tarefa elegível. Estado e checkpoints tornam a retomada independente do contexto de chat.

`concluir` exige commit, ownership, testes específicos, suite completa, compileall e diff check, além de confirmação explícita de revisão semântica via --accept-reviewed. Depois cria commit de bookkeeping com TASKS.md e checkpoint. A atualização é retomável se houver interrupção entre estado done e o commit de bookkeeping. Logs brutos de testes não são persistidos. O controlador pressupõe um único coordenador; trava local impede dois comandos de mutação simultâneos.

## Entrega
Depois de 40/40, QLT-04 deve fornecer evidências e artefatos conforme FINAL_ACCEPTANCE.md. Rever a branch isolada e integrar por merge/cherry-pick deliberado. Não executar merge no branch principal, push ou deploy automaticamente. O status indica caminho da branch/clone para revisão.

Revisão vigente de recusas: ler docs/REFUSAL-USER-CHOICE.md (contrato 1.1). A regra é uniforme entre provedores e países; detecção de recusa não julga a legitimidade da pergunta.

## Outros repositórios

O controlador aceita outro repositório, pacote e projeção de tarefas. Sem parâmetros, nada muda
neste repositório (pacote `backlog/harness-implementation`, `TASKS.md`, gate do pacote).

```bash
python3 tools/alfred_backlog.py --repo /caminho/outro --pacote plano/pacote --tasks plano/TAREFAS.md iniciar
# ou ALFRED_BACKLOG_REPO / ALFRED_BACKLOG_PACOTE / ALFRED_BACKLOG_TASKS, ou um backlog.json no outro repositório:
#   {"pacote": "plano/pacote", "tasks": "plano/TAREFAS.md", "papeis": {"APP": "dev"}, "copiar": []}
```

O pacote precisa de `manifest.yaml` (JSON) com `tasks` (id, dependencies, ownership, task_file,
test_command, opcional test_file) e, opcionalmente, `implementation_root` e `verification`
(full_suite, compile). Se o pacote não trouxer `tools/backlog.py`, o gate genérico
`tools/backlog_gate.py` aplica as mesmas regras (ownership, teste obrigatório não vazio, suite,
compilação, diff check, árvore limpa). Pacote, tasks e papéis ficam gravados nos metadados da
execução, e a retomada usa a mesma configuração. Caminhos absolutos ou com `..` são recusados.
Prova: `tools/test_backlog_generico.py` (repositório fixture temporário).
