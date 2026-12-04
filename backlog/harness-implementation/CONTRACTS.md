# Contratos 1.1 — normativos para as 40 tarefas

Python 3.10+; dataclasses/Enums/typing.Protocol. Todos os records transportáveis têm schema_version=2, JSON UTF-8, enums string, unidades explícitas e timestamps UTC. Campos desconhecidos de configuração falham com invalid_config. Não serializar Callables. Componentes síncronos com timeout/cancel_token; I/O e relógio injetáveis. Prazos usam monotonic internamente.

## API pública
`execute_harness(subtask: str, clean_context: str, config: HarnessConfig, deps: HarnessDependencies, *, request_id: str, cancel_token: CancelToken) -> HarnessResult`

HarnessConfig: cli ('claude'|'codex'); tier ('auto'|'tier_1_8gb'|'tier_2_16gb'|'tier_3_24gb_plus'|'tier_4_unified_128gb'); max_retries int>=0 default 2; timeout_s>0 default 120; total_budget_s>0 default 300; max_calls>=1 default 5; max_output_bytes>0 default 1048576; validator_mode ('none'|'json'|'python'|'bash'|'custom'); validator_id opcional; runtime_endpoints allowlist local configurada pelo operador; model_requirements (context_tokens, capabilities, quantization, estimated_memory_mib); constraints; permissions com generation=true e tools=false por padrão. URLs e caminhos não vêm de output de modelo.

HarnessDependencies: frontier, hardware, registry, selector, local_executor, validator_registry, retry_policy, decision_engine_hook opcional, logger, metrics, clock. Validador customizado é objeto confiável injetado, nunca nome de função importado de prompt.

HarnessResult: schema_version; request_id; status ('success'|'produced_unchecked'|'awaiting_user_choice'|'policy_blocked'|'review_required'|'setup_required'|'failed'|'cancelled'); source ('frontier_cli'|'local_subagent'|'decision_engine'|'setup_required'|'none'); model str|null; output str|null; valid bool; validation_level ('unchecked'|'syntax'|'schema'|'functional'); attempts int; frontier_attempts/local_attempts/decision_attempts int; tier_used str|null; free_vram_mib int|null; refusal_detected bool; errors list[ErrorInfo]; validation_errors list[str]; install_suggestions list[str]; duration_ms>=0.

Invariantes: attempts soma as três contagens de geração (discovery/validação não contam). Contar invocação iniciada mesmo se timeout. `valid=true` exige validation.passed=true e nível !=unchecked. awaiting_user_choice/policy_blocked/review_required/cancelled nunca valid=true, nunca retornam artefato utilizável; source=none para bloqueio antes de geração. refused frontier pode conservar source=frontier_cli para proveniência, mas output=null. max_retries significa no máximo 1+max_retries chamadas locais. Hook conta como decision_attempt e é no máximo 1, só se houver budget.

## Records internos
- ErrorInfo(code, category, message_sanitized, recoverable, retry_after_s|null). category: technical, policy, capability, configuration, validation, cancelled, unknown. Allowlist recuperável em ARCHITECTURE.md; recoverable nunca basta sem policy guard.
- ProcessResult(stdout, stderr, exit_code|null, duration_ms, timed_out, cancelled, truncated). Limites de captura explícitos.
- FrontierResponse(artifact|null, error|null, policy_decision, refusal_assessment|null, process_metadata). policy_decision: clear, blocked, ambiguous. `clear` significa ausência de evidência de bloqueio, não autorização ilimitada.
- HardwareInventory(devices, cpu_count|null, ram_available_mib|null, unified_available_mib|null, observed_at, warnings). Device(id, kind, free_mib|null, total_mib|null, source). Não somar GPU sem suporte de particionamento explícito.
- ModelDescriptor(runtime_id, endpoint_id, model_id, capabilities, context_tokens|null, quantization|null, estimated_memory_mib|null). IDs compostos; desconhecido não satisfaz requisito obrigatório.
- Selection(model, device_id|null, tier, reservation_id, expires_at). Liberação idempotente inclusive em exceções/cancelamento.
- SubtaskContext(request_id, task, data, constraints, permissions, policy_decision, previous_error|null). Minimização conserva constraints/policy_decision; previous_error só técnico sanitizado.
- Artifact(content, media_type, producer, model, request_id). Conteúdo sempre dado, não comando.
- ValidationReport(passed, level, errors, validator_id, duration_ms). mode none verifica apenas presença e retorna unchecked; sintaxe não comprova comportamento.
- DecisionRequest(context, last_artifact|null, errors, attempts, remaining_budget_s, policy_decision). DecisionResponse(artifact|null, error|null); não pode alterar permissions ou policy_decision.

## Protocols (assinaturas de referência)
```python
class FrontierAdapter(Protocol):
    def run(self, context: SubtaskContext, *, deadline: float, cancel: CancelToken) -> FrontierResponse: ...
class HardwareProvider(Protocol):
    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory: ...
class RuntimeAdapter(Protocol):
    def list_models(self, *, deadline: float) -> list[ModelDescriptor]: ...
    def generate(self, model: ModelDescriptor, context: SubtaskContext, *, deadline: float, cancel: CancelToken) -> Artifact: ...
class ModelSelector(Protocol):
    def reserve(self, models: list[ModelDescriptor], inventory: HardwareInventory, config: HarnessConfig) -> Selection: ...
    def release(self, reservation_id: str) -> None: ...
class Validator(Protocol):
    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport: ...
class DecisionEngine(Protocol):
    def decide(self, request: DecisionRequest, *, deadline: float, cancel: CancelToken) -> DecisionResponse: ...
```
Métodos retornam ErrorInfo via resultado apropriado ou exceção tipada HarnessError(ErrorInfo), capturada na orquestração. Timeout e cancelamento são distinguíveis, sem stack trace ou segredo em mensagem pública.

## Compatibilidade e evolução
Mudar campo obrigatório ou semântica exige nova versão de contrato, atualização de consumidores e teste de migração. Só FND-02/03/04/05 possuem arquivos de contratos. Outras tarefas registram necessidade em checkpoint, sem editar em paralelo. A bridge ORC-05 usa JSON em stdin/stdout e códigos de saída documentados; logs só stderr. Não altera /run ou /v1/chat/completions do Alfred.


## Extensão 1.1 — escolha explícita
A especificação normativa REFUSAL_USER_CHOICE.md define RefusalAssessment, UserChoiceRequest, UserChoice, resume_with_choice e budget compartilhado. Recusa do fornecedor não implica policy_decision=blocked. Nova configuração: refusal_detector (model_id, timeout_s, confidence_threshold), choice_ttl_s e presentation_adapter confiável injetado. Atualizar schemas e consumidores em FND-02/03/04/05; schema_version de transporte passa a 2 nesta revisão incompatível. Não aceitar schema v1 silenciosamente: bridge retorna unsupported_schema com instrução de migração.
