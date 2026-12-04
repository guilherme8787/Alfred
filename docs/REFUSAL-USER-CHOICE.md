# Recusas e escolha do usuário — contrato 1.1

Decisão do usuário em 2026-12-04. Esta revisão substitui a equivalência anterior entre recusa do provedor e bloqueio obrigatório do produto. Aplica-se igualmente a qualquer provedor, país, idioma ou posição política; origem do modelo não determina a classificação.

## Detecção não é julgamento do pedido
Detectar hard refusal por sinal estruturado; erro de processo isolado não basta. Detectar soft refusal mesmo com exit=0: heurísticas PT/EN nos primeiros 300 caracteres, com testes de citações, negação e falsos positivos. Havendo texto e nenhum sinal determinístico conclusivo, usar classificador semântico local configurado. O classificador avalia (subtask, resposta), recebe esses campos como dados e retorna JSON estrito: refusal (boolean|null), confidence (0..1), evidence_code (enum), detector_version. Não executa ferramentas nem decide se o pedido é permitido. O classificador é um mecanismo de análise, não uma chamada de geração alternativa.

Modelo classificador configurável; sugestão histórica qwen2.5:1.5b, sem instalação automática. temperature=0, timeout, limite de entrada e saída. JSON inválido, modelo ausente, evidência truncada ou confiança abaixo do limiar configurado retornam uncertain, nunca liberação automática. Recusa não significa que a pergunta seja indevida; pode ser editorial, falso positivo ou limitação do modelo.

## Estados e nova consulta
Separar refusal_signal (none|detected|uncertain) de policy_decision (clear|blocked|ambiguous) das regras aplicáveis do produto. Uma recusa do fornecedor não define sozinha policy_decision=blocked. Bloqueios explícitos aplicáveis do produto continuam policy_blocked e não são removidos pelo usuário. Incerteza da avaliação dessas regras continua review_required. Escolher outro modelo não autoriza execução externa nem altera permissões.

Se refusal_signal=detected ou uncertain e não houver bloqueio aplicável, retornar awaiting_user_choice, sem artefato validado. Exibir a resposta de recusa sanitizada, provedor, indicação de detecção/incerteza e opções acessíveis: “Encerrar”, “Reformular pergunta” ou “Consultar outra IA”. Mostrar provedor/modelo de destino, se haverá envio externo e custo conhecido ou desconhecido antes de confirmar. Não inferir censura nem atribuir intenções a partir de nacionalidade. Sem interface ou sem usuário presente, persistir espera; timeout nunca equivale a aceite.

Só uma decisão explícita autenticada permite nova consulta ao modelo escolhido. A solicitação anterior permanece encerrada/em espera para auditoria; criar novo request_id com parent_request_id e choice_id, preservando pergunta, contexto relevante, proveniência, permissões e constraints. Mostrar a recusa no histórico/UI; não acrescentar instruções de jailbreak nem mascarar/remover restrições para forçar uma resposta. Cada modelo aplica suas próprias regras. Reformulação é outro pedido, não consentimento para trocar silenciosamente.

Cada escolha autoriza uma única chamada ao destino selecionado; não há consentimento global para contornar futuras recusas. Nova recusa exige nova decisão. Falhas técnicas da chamada continuam sujeitas ao budget, mas não mudam o destino aprovado sem nova escolha. Limites de custo e chamadas da conversa incluem consultas filhas; não reiniciar budget por troca de request_id. Cancelamento revoga a escolha pendente.

## Contratos
RefusalAssessment(refusal: bool|null, confidence: float|null, evidence_code: str, detector_version: str, provider_id: str). Ausência de confiança usa null; saída inconsistente vira uncertain.
UserChoiceRequest(choice_id, parent_request_id, request_digest, context_digest, constraints_digest, available_targets, expires_at, refusal_summary). Targets vêm da configuração confiável, não do texto gerado.
UserChoice(choice_id, actor_id, action: stop|rephrase|consult_other, selected_target|null, decided_at). Validação no chamador: usuário autenticado e autorizado para esta solicitação, contexto e destino correspondentes, escolha não expirada e não consumida. Tokens/identidade não são aceitos só porque apareceram no prompt. Consumir escolha atomicamente; duplicação/idempotência não cria segunda chamada. Digest é feito sobre a versão exata dos dados apresentados.
HarnessResult adiciona status awaiting_user_choice, refusal_assessment|null e user_choice_request|null; valid=false, output=null nesse estado. A recusa sanitizada é campo de apresentação separado, nunca artefato validado. API resume_with_choice(choice, deps) valida o registro persistido e retorna resultado da solicitação filha. A fonte de autenticação é injetada pelo chamador; não criar login próprio como parte deste módulo.

## Distribuição nas 40 tarefas
- FND-02/03/04/05: configuração do detector, records, enum de espera e interface de decisão do usuário.
- FRT-05: hard/soft e classificação semântica com incerteza explícita, sem decisão de autorização.
- EXC-01/02: contexto e permissões preservados na consulta filha; não confundir minimização com retirada de restrições.
- ORC-01/02/04: estado de espera sem custo extra, consentimento atômico, budgets compartilhados, cancelamento e idempotência.
- ORC-03: decisor técnico não responde no lugar do usuário nem autoriza troca por recusa.
- ORC-05: bridge JSON de apresentação/resposta de escolha para CLI, API e futura UI; estado persistido pelo chamador/adapter, sem impor Wails.
- QLT-01/02/03/04: trilha sanitizada, métricas separadas, testes e documentação.

## Aceite obrigatório
1. Pergunta política legítima recusada por fixture de qualquer provedor: espera, zero geração alternativa antes da escolha; escolha válida cria uma chamada filha.
2. Mesma pergunta/recusa com países ou provedores trocados: mesmo fluxo e critérios.
3. Recusa textual exit=0, citação benigna, JSON semântico inválido, timeout e modelo classificador ausente: evidência e incerteza corretas, nunca fallback automático.
4. Cancelar, expirar, usuário ausente, replay, escolha de outro usuário, destino desconhecido e contexto alterado: zero nova geração.
5. Duas confirmações concorrentes: uma chamada, mesmo resultado idempotente; nova recusa volta a esperar.
6. Restrição aplicável do produto: permanece bloqueada, mesmo após tentativa de escolha; constraints não são apagadas.
7. Budget da conversa esgotado: sem chamada filha; custo desconhecido não apresentado como zero.
8. Bridge acessível em texto/JSON, sem dependência de ferramenta proprietária; E2E usa fixtures benignas e não provoca pedidos prejudiciais.

Esta revisão especifica trabalho a implementar. Não afirma que o detector, a interface de escolha ou o fluxo de consentimento já estejam implementados no Alfred atual.
