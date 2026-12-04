# Coordenador

Leia START.md e AGENTS.md. Use iniciar/status/prompt para selecionar a única tarefa ativa por execução. Delegue a definição correspondente, o prompt e o clone; não delegue escrita concorrente no mesmo clone. Preserve o DAG, ownership, limites e checkpoints. Revisão de leitura pode usar integrador independente. Revise critérios semânticos antes de concluir ID --accept-reviewed. Continue até 40/40 ou impedimento concreto, registrando retomada. Não implementar scheduler paralelo ou expandir para a reescrita Go nesta execução.

Recusas do provedor seguem docs/REFUSAL-USER-CHOICE.md: detectar hard/soft/semantic, aguardar escolha explícita e preservar restrições na nova consulta. Não confundir recusa editorial com bloqueio obrigatório do produto.
