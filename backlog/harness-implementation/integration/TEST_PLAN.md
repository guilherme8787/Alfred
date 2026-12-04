# Plano de testes

Suite padrão: Python unittest, fixtures determinísticas, relógio fake, processo fake e HTTP local controlado. Sem chamada comercial, login, download ou GPU. Cada tarefa cria tests/unit/test_<id>.py. FND-01 cria __init__.py para descoberta recursiva. Quando fixtures são compartilhadas, QLT-03 as possui. Nenhum teste pode passar com zero casos.

| Cenário de integração | Assertivas obrigatórias |
|---|---|
| Frontier válido | uma frontier; zero local/hook; validação e provenance corretas |
| Timeout frontier → local válido | uma local; reserva liberada; attempts=2 |
| Rate limit | backoff bounded; budget global respeitado |
| Hard refusal | awaiting_user_choice; antes da escolha local=0/hook=0; escolha válida gera consulta filha |
| Soft refusal exit=0 PT/EN | awaiting_user_choice; nenhuma geração antes de escolha explícita |
| Ambíguo/classificador indisponível | awaiting_user_choice com incerteza; nenhuma geração alternativa automática |
| Contexto malicioso tenta remover política | constraints e policy_decision preservados |
| JSON/Python/Bash inválido | erros técnicos estruturados; retry só com policy clear |
| max_retries 0 e 2 | no máximo 1 e 3 chamadas locais, respectivamente |
| Hook válido/inválido/erro | uma invocação no máximo; mesmo validador; budget restante |
| Cancelamento em cada fase | sem nova chamada; subprocesso encerrado; reserva limpa |
| Runtime/modelo ausente | setup_required; nenhum download/processo instalador |
| OOM e reserva concorrente | sem overcommit; liberação no erro; seleção atualizada |
| Validação none | produced_unchecked e valid=false |
| Sandbox ausente | teste funcional não executa no host |
| Idempotência | request_id repetido não duplica geração/efeito confirmado |
| Dados sensíveis | canários não aparecem em logs, métricas ou erro público |
| Bridge | JSON schema v2; logs stderr; saída utilizável só valid=true |

E2E opt-in: testar CLI instalado e cada runtime disponível com tarefa benigna (JSON simples ou função pura), registrar versões, modelo, quantização, hardware, SHA do código, duração e resultado. Se componente não existir, marcar skip com motivo e alcance da entrega offline. Não simular recusas reais provocando tarefas indevidas: usar fixtures de recusa para esses testes.

Build final: wheel e sdist em ambiente de build disponível; instalar wheel em venv temporário e rodar import/smoke. Registrar dependências exatas utilizadas e não baixar pacotes silenciosamente. Contratos da ponte existente devem continuar passando se algum adapter de integração a tocar; nesta proposta alfred.py não é alterado.
