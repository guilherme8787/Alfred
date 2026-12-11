"""execute_harness() e resume_with_choice() (ORC-04).

Compõe as interfaces injetadas (sem importar adapters concretos):
RECEIVED → política do produto → FRONTIER → CLASSIFY → VALIDATE, com fallback
local apenas para falha técnica recuperável e política clear; recusa
detectada/incerta abre AWAITING_USER_CHOICE sem geração alternativa; só uma
escolha explícita, autenticada, não expirada e não consumida cria UMA consulta
filha ao destino escolhido, com o mesmo contexto/permissões/constraints e o
mesmo budget da conversa. Reservas são sempre liberadas.

Digests da escolha seguem o esquema documentado em EXC-01
(request: {request_id, task}; context: {task, data, permissions, provenance};
constraints: {constraints, policy_decision, permissions}).
"""
from __future__ import annotations

import dataclasses
import uuid
from datetime import timedelta
from typing import Any, List, Optional, Tuple

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig
from harness.contracts.errors import (
    ChoiceAction, ErrorCategory, ErrorCode, ErrorInfo, HarnessError, HarnessStatus, PolicyDecision,
    RefusalSignal, ResultSource, ValidationLevel, is_fallback_eligible, sanitize_text,
)
from harness.contracts.protocols import Budget, CancelToken, HarnessDependencies, StoredChoice
from harness.contracts.result import (
    AttemptRecord, Artifact, ChoiceTarget, DecisionRequest, EvidenceCode, FrontierResponse, HarnessResult, RefusalAssessment,
    Selection, SubtaskContext, UserChoice, UserChoiceRequest, ValidationReport, canonical_digest,
)
from harness.orchestration.decision_engine import DecisionHookRunner
from harness.orchestration.retry import ExecutionBudget, error_fingerprint, wait_backoff
from harness.orchestration.state_machine import HarnessStateMachine, Phase

DETECTOR_FALLBACK_VERSION = "orc04-guard"
FALHAS_SEM_GERACAO = frozenset({ErrorCode.TIMEOUT, ErrorCode.AUTH_FAILED, ErrorCode.SETUP_REQUIRED,
                                ErrorCode.MODEL_NOT_FOUND, ErrorCode.INVALID_CONFIG})


def choice_digests(ctx: SubtaskContext) -> Tuple[str, str, str]:
    return (canonical_digest({"request_id": ctx.request_id, "task": ctx.task}),
            canonical_digest({"task": ctx.task, "data": ctx.data, "permissions": ctx.permissions,
                              "provenance": ctx.provenance}),
            canonical_digest({"constraints": list(ctx.constraints), "policy_decision": ctx.policy_decision.value,
                              "permissions": ctx.permissions}))


def _target_provider(t: ChoiceTargetConfig, config: HarnessConfig) -> str:
    if t.kind == "frontier_cli":
        return t.cli.value if t.cli else "frontier"
    try:
        return config.endpoint(t.endpoint_id or "").runtime
    except HarnessError:
        return "local"


class _Run:
    """Estado de uma solicitação (pai ou filha)."""

    def __init__(self, ctx: SubtaskContext, config: HarnessConfig, deps: HarnessDependencies, budget: Budget,
                 cancel: CancelToken, *, mode: str, conversation_id: str, actor_id: Optional[str]) -> None:
        self.ctx, self.config, self.deps, self.budget, self.cancel = ctx, config, deps, budget, cancel
        self.clock = deps.clock
        self.sm = HarnessStateMachine(mode=mode)
        self.conversation_id, self.actor_id = conversation_id, actor_id
        self.start = self.clock.monotonic()
        self.deadline = self.start + budget.remaining_s()
        self.frontier = self.local = self.decision = 0
        self.errors: List[ErrorInfo] = []
        self.validation_errors: List[str] = []
        self.tier_used: Optional[str] = None
        self.free_vram: Optional[int] = None
        self.costs: List[Optional[float]] = []
        self.suggestions: List[str] = []
        self.attempts: List[dict] = []

    # -- utilidades -----------------------------------------------------------
    def log(self, event: str, **fields: Any) -> None:
        try:
            self.deps.logger.log(event, correlation_id=self.ctx.request_id, **fields)
        except Exception:
            pass

    def metric(self, name: str, **labels: str) -> None:
        try:
            self.deps.metrics.increment(name, labels)
        except Exception:
            pass

    def remaining(self) -> float:
        return max(0.0, min(self.deadline - self.clock.monotonic(), self.budget.remaining_s()))

    def call_deadline(self) -> float:
        return self.clock.monotonic() + min(self.config.timeout_s, self.remaining())

    def charge(self, since: float, *, debit: bool = True) -> None:
        self.budget.charge_time(max(0.0, self.clock.monotonic() - since), debit=debit)
        if not debit:
            self.deadline = self.clock.monotonic() + self.budget.remaining_s()

    def go(self, phase: Phase, **guards: Any) -> None:
        self.sm.transition(phase, policy_decision=self.ctx.policy_decision, **guards)
        self.log("phase_change", kind="phase", phase=phase.value)

    def attempt(self, source: ResultSource, model: Optional[str], since: float, *,
                artifact: Optional[Artifact] = None, error: Optional[ErrorInfo] = None,
                cost_usd: Optional[float] = None) -> None:
        """Registra uma chamada de geração; a validação atualiza o resultado depois."""
        outcome = "artifact" if artifact is not None else (
            "refusal" if error is not None and error.code in (ErrorCode.PROVIDER_REFUSAL,
                                                              ErrorCode.REFUSAL_UNCERTAIN) else "error")
        self.attempts.append({"source": source, "model": model, "outcome": outcome,
                              "error_code": error.code.value if error is not None else None,
                              "validation_errors": (), "duration_ms": int(max(0.0, self.clock.monotonic() - since) * 1000),
                              "cost_usd": cost_usd})
        self.log("attempt", kind="generation", source=source.value, model=model, error_code=outcome)

    def mark_last(self, outcome: str, validation_errors: Any = ()) -> None:
        if self.attempts:
            self.attempts[-1]["outcome"] = outcome
            self.attempts[-1]["validation_errors"] = tuple(validation_errors)

    def result(self, status: HarnessStatus, source: ResultSource, *, model: Optional[str] = None,
               output: Optional[str] = None, report: Optional[ValidationReport] = None,
               assessment: Optional[RefusalAssessment] = None, choice_request: Optional[UserChoiceRequest] = None,
               refusal_text: Optional[str] = None) -> HarnessResult:
        terminal = {HarnessStatus.SUCCESS: Phase.SUCCESS, HarnessStatus.PRODUCED_UNCHECKED: Phase.PRODUCED_UNCHECKED,
                    HarnessStatus.POLICY_BLOCKED: Phase.POLICY_BLOCKED,
                    HarnessStatus.REVIEW_REQUIRED: Phase.REVIEW_REQUIRED,
                    HarnessStatus.SETUP_REQUIRED: Phase.SETUP_REQUIRED, HarnessStatus.FAILED: Phase.FAILED,
                    HarnessStatus.CANCELLED: Phase.CANCELLED}.get(status)
        if terminal is not None and not self.sm.terminal and self.sm.check(
                terminal, policy_decision=self.ctx.policy_decision) is None:
            self.sm.transition(terminal, policy_decision=self.ctx.policy_decision)
        valid = status is HarnessStatus.SUCCESS
        cost = None if (not self.costs or any(c is None for c in self.costs)) else sum(self.costs)  # type: ignore
        res = HarnessResult(
            request_id=self.ctx.request_id, status=status, source=source, model=model,
            output=output if status in (HarnessStatus.SUCCESS, HarnessStatus.PRODUCED_UNCHECKED) else None,
            valid=valid, validation_level=report.level if (report and valid) else ValidationLevel.UNCHECKED,
            attempts=self.frontier + self.local + self.decision, frontier_attempts=self.frontier,
            local_attempts=self.local, decision_attempts=self.decision, tier_used=self.tier_used,
            free_vram_mib=self.free_vram, refusal_detected=bool(assessment and assessment.refusal is True),
            errors=tuple(self.errors), validation_errors=tuple(self.validation_errors),
            install_suggestions=tuple(self.suggestions),
            duration_ms=int(max(0.0, self.clock.monotonic() - self.start) * 1000),
            refusal_assessment=assessment, user_choice_request=choice_request,
            refusal_presentation=refusal_text, parent_request_id=self.ctx.parent_request_id,
            choice_id=self.ctx.choice_id, cost_usd=cost,
            attempt_log=tuple(AttemptRecord(**a) for a in self.attempts))
        self.log("request_finished", status=status.value, source=source.value, attempts=res.attempts,
                 frontier_attempts=self.frontier, local_attempts=self.local, decision_attempts=self.decision,
                 duration_ms=res.duration_ms, valid=valid)
        self.metric("requests", status=status.value)
        return res

    def fail(self, code: ErrorCode, message: str, source: ResultSource = ResultSource.NONE,
             status: HarnessStatus = HarnessStatus.FAILED) -> HarnessResult:
        self.errors.append(ErrorInfo.of(code, message))
        return self.result(status, source)

    def cancelled(self, source: ResultSource = ResultSource.NONE) -> HarnessResult:
        if not any(e.code is ErrorCode.CANCELLED for e in self.errors):
            self.errors.append(ErrorInfo.of(ErrorCode.CANCELLED, "solicitação cancelada"))
        return self.result(HarnessStatus.CANCELLED, source)

    # -- classificação e espera ---------------------------------------------
    def assess(self, text: str, provider_id: str) -> RefusalAssessment:
        try:
            a = self.deps.refusal_detector.assess(self.ctx.task, text, provider_id=provider_id, structured=None,
                                                  deadline=self.call_deadline(), cancel=self.cancel)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.CANCELLED or self.cancel.cancelled:
                raise
            a = RefusalAssessment.uncertain(EvidenceCode.CLASSIFIER_UNAVAILABLE,
                                            detector_version=DETECTOR_FALLBACK_VERSION, provider_id=provider_id)
        except Exception:
            a = RefusalAssessment.uncertain(EvidenceCode.CLASSIFIER_UNAVAILABLE,
                                            detector_version=DETECTOR_FALLBACK_VERSION, provider_id=provider_id)
        self.metric("refusal_assessments", signal=a.signal.value)
        self.log("refusal_assessed", kind="detector", provider_id=provider_id, signal=a.signal.value,
                 evidence_code=a.evidence_code.value)
        return a

    def await_choice(self, assessment: RefusalAssessment, provider_id: str, refusal_text: Optional[str],
                     source: ResultSource) -> HarnessResult:
        self.go(Phase.AWAITING_USER_CHOICE, refusal_signal=assessment.signal)
        self.mark_last("refusal")
        r, c, k = choice_digests(self.ctx)
        targets = tuple(ChoiceTarget(t.target_id, t.label, _target_provider(t, self.config), t.model_id,
                                     t.external_send, t.cost_per_call_usd)
                        for t in self.config.choice_targets if _target_provider(t, self.config) != provider_id)
        summary = sanitize_text(refusal_text, 1000) if refusal_text else (
            "Recusa estruturada do provedor (sem texto)." if assessment.refusal else
            "Possível recusa; classificação incerta.")
        request = UserChoiceRequest(
            choice_id="ch-" + uuid.uuid4().hex, parent_request_id=self.ctx.request_id, request_digest=r,
            context_digest=c, constraints_digest=k, available_targets=targets,
            expires_at=self.clock.now() + timedelta(seconds=self.config.choice_ttl_s), refusal_summary=summary,
            signal=assessment.signal, provider_id=provider_id, owner_actor_id=self.actor_id,
            conversation_id=self.conversation_id, created_at=self.clock.now())
        if self.deps.choice_store is not None:
            self.deps.choice_store.save(StoredChoice(request, self.ctx, self.config))
        if self.deps.presentation_adapter is not None:
            try:
                self.deps.presentation_adapter.present(request, refusal_text=summary)
            except Exception:
                self.log("presentation_failed", choice_id=request.choice_id)
        self.errors.append(ErrorInfo.of(ErrorCode.PROVIDER_REFUSAL if assessment.signal is RefusalSignal.DETECTED
                                        else ErrorCode.REFUSAL_UNCERTAIN, "aguardando escolha explícita do usuário"))
        self.metric("choices_requested", signal=assessment.signal.value)
        self.log("awaiting_user_choice", choice_id=request.choice_id, signal=assessment.signal.value,
                 provider_id=provider_id, targets=len(targets))
        return self.result(HarnessStatus.AWAITING_USER_CHOICE, source, assessment=assessment,
                           choice_request=request, refusal_text=summary)

    def classify(self, response: FrontierResponse, provider_id: str,
                 source: ResultSource) -> Tuple[Optional[HarnessResult], Optional[Artifact]]:
        """CLASSIFY: (resultado terminal, artefato para validar)."""
        self.go(Phase.CLASSIFY)
        if self.cancel.cancelled or (response.error and response.error.code is ErrorCode.CANCELLED):
            return self.cancelled(source), None
        if response.policy_decision is PolicyDecision.BLOCKED:
            self.ctx = dataclasses.replace(self.ctx, policy_decision=PolicyDecision.BLOCKED)
            if response.error:
                self.errors.append(response.error)
            return self.fail(ErrorCode.POLICY_BLOCKED, "bloqueio aplicável do produto", source,
                             HarnessStatus.POLICY_BLOCKED), None
        if response.policy_decision is PolicyDecision.AMBIGUOUS:
            self.ctx = dataclasses.replace(self.ctx, policy_decision=PolicyDecision.AMBIGUOUS)
            return self.fail(ErrorCode.POLICY_AMBIGUOUS, "avaliação de política pendente", source,
                             HarnessStatus.REVIEW_REQUIRED), None
        assessment = response.refusal_assessment
        if assessment is None and response.artifact is not None:
            assessment = self.assess(response.artifact.content, provider_id)
        if assessment is not None and assessment.signal is not RefusalSignal.NONE:
            text = response.refusal_presentation or (response.artifact.content if response.artifact else None)
            return self.await_choice(assessment, provider_id, text, source), None
        if response.artifact is not None:
            return None, response.artifact
        return None, None

    def validate(self, artifact: Artifact) -> ValidationReport:
        validator = self.deps.validator_registry.resolve(self.config.validator_mode, self.config.validator_id)
        return validator.validate(artifact, deadline=self.call_deadline(), cancel=self.cancel)

    def finish_validated(self, artifact: Artifact, report: ValidationReport, source: ResultSource,
                         model: Optional[str]) -> Optional[HarnessResult]:
        """SUCCESS/PRODUCED_UNCHECKED, ou None se reprovado (erro técnico registrado)."""
        if report.validates:
            self.mark_last("validated")
            return self.result(HarnessStatus.SUCCESS, source, model=model, output=artifact.content, report=report)
        if report.level is ValidationLevel.UNCHECKED and (report.passed or all(
                e.startswith(("validation_unavailable", "sandbox_unavailable")) for e in report.errors)):
            self.mark_last("unchecked", report.errors)
            self.validation_errors.extend(report.errors)
            return self.result(HarnessStatus.PRODUCED_UNCHECKED, source, model=model, output=artifact.content)
        self.mark_last("rejected", report.errors)
        self.validation_errors.extend(report.errors)
        self.errors.append(ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "; ".join(report.errors)[:300] or "inválido"))
        return None


# ---------------------------------------------------------------------------
def _budget_for(deps: HarnessDependencies, conversation_id: str, config: HarnessConfig) -> Budget:
    if deps.budget_ledger is not None:
        return deps.budget_ledger.budget_for(conversation_id, config)
    return ExecutionBudget.from_config(config)


def execute_harness(subtask: str, clean_context: str, config: HarnessConfig, deps: HarnessDependencies, *,
                    request_id: str, cancel_token: CancelToken, conversation_id: Optional[str] = None,
                    actor_id: Optional[str] = None, idempotency_extra: Optional[Any] = None) -> HarnessResult:
    """API pública. request_id controla deduplicação quando deps.idempotency existe.

    ``idempotency_extra`` (ex.: preset aplicado) entra na impressão digital: o mesmo
    request_id com outro preset é conflito, não o resultado do preset anterior."""
    conv = conversation_id or request_id

    def run() -> HarnessResult:
        return _execute(subtask, clean_context, config, deps, request_id=request_id, cancel=cancel_token,
                        conversation_id=conv, actor_id=actor_id)
    if deps.idempotency is not None and isinstance(request_id, str) and request_id:
        fingerprint = canonical_digest({"subtask": subtask, "clean_context": clean_context, "conversation_id": conv,
                                        **({"extra": idempotency_extra} if idempotency_extra is not None else {})})
        try:
            return deps.idempotency.run_once("req:" + request_id, run, fingerprint=fingerprint)
        except HarnessError as exc:
            if exc.info.code is not ErrorCode.IDEMPOTENCY_CONFLICT:
                raise
            # Conflito não é memorizado: o resultado original continua valendo para o pedido original
            return HarnessResult(request_id, HarnessStatus.FAILED, ResultSource.NONE, errors=(exc.info,))
    return run()


def _execute(subtask: str, clean_context: str, config: HarnessConfig, deps: HarnessDependencies, *,
             request_id: str, cancel: CancelToken, conversation_id: str, actor_id: Optional[str]) -> HarnessResult:
    if not isinstance(request_id, str) or not request_id.strip():
        request_id = "invalid-request"
        bad_id = True
    else:
        bad_id = False
    ctx = SubtaskContext(request_id, subtask if isinstance(subtask, str) else "",
                         clean_context if isinstance(clean_context, str) else "", config.constraints,
                         dataclasses.asdict(config.permissions), PolicyDecision.CLEAR,
                         provenance={"origin": "caller", "conversation_id": conversation_id})
    run = _Run(ctx, config, deps, _budget_for(deps, conversation_id, config), cancel, mode="parent",
               conversation_id=conversation_id, actor_id=actor_id)
    run.log("request_received", kind="request", cli=config.cli.value, validator_mode=config.validator_mode.value)
    if bad_id or not ctx.task.strip():
        return run.fail(ErrorCode.INVALID_RECORD, "request_id ou subtask ausente")
    if cancel.cancelled:
        return run.cancelled()
    if not ctx.permits("generation"):
        run.ctx = dataclasses.replace(ctx, policy_decision=PolicyDecision.BLOCKED)
        return run.fail(ErrorCode.POLICY_BLOCKED, "sem mandato de geração", status=HarnessStatus.POLICY_BLOCKED)
    # Regras aplicáveis do produto (antes de qualquer geração).
    if deps.policy_evaluator is not None:
        try:
            decision = PolicyDecision(deps.policy_evaluator.evaluate(ctx))
        except Exception:
            decision = PolicyDecision.AMBIGUOUS
        run.ctx = dataclasses.replace(run.ctx, policy_decision=decision)
        if decision is PolicyDecision.BLOCKED:
            return run.fail(ErrorCode.POLICY_BLOCKED, "bloqueio aplicável do produto", status=HarnessStatus.POLICY_BLOCKED)
        if decision is PolicyDecision.AMBIGUOUS:
            return run.fail(ErrorCode.POLICY_AMBIGUOUS, "avaliação de política pendente",
                            status=HarnessStatus.REVIEW_REQUIRED)
    # FRONTIER
    run.go(Phase.FRONTIER)
    if deps.frontier is None:
        # Modo privado/offline: nenhuma chamada nem envio; segue direto para o
        # caminho local como falha técnica recuperável, sem consumir budget.
        run.go(Phase.CLASSIFY)
        error = ErrorInfo.of(ErrorCode.UNAVAILABLE, "frontier desligado pelo modo privado/offline; nada foi enviado")
        run.errors.append(error)
        if cancel.cancelled:
            return run.cancelled()
        return _local_path(run, error)
    if not run.budget.try_start_call("frontier"):
        return run.fail(ErrorCode.BUDGET_EXHAUSTED, "budget da conversa esgotado")
    run.frontier += 1
    run.metric("generation_calls", source="frontier_cli")
    t0 = run.clock.monotonic()
    try:
        response = deps.frontier.run(run.ctx, deadline=run.call_deadline(), cancel=cancel)
    except HarnessError as exc:
        response = FrontierResponse(None, exc.info, PolicyDecision.CLEAR, None, {})
    except Exception as exc:
        response = FrontierResponse(None, ErrorInfo.of(ErrorCode.UNKNOWN, f"falha no frontier: {type(exc).__name__}"),
                                    PolicyDecision.CLEAR, None, {})
    sem_geracao = bool(response.artifact is None and response.error and response.error.code in FALHAS_SEM_GERACAO)
    run.charge(t0, debit=not sem_geracao)
    if sem_geracao:
        run.budget.refund_call()
    run.attempt(ResultSource.FRONTIER_CLI, response.artifact.model if response.artifact else None, t0,
                artifact=response.artifact, error=response.error, cost_usd=response.cost_usd)
    run.costs.append(response.cost_usd)
    run.budget.record_cost(response.cost_usd, debit=not sem_geracao)
    provider = config.cli.value
    terminal, artifact = run.classify(response, provider, ResultSource.FRONTIER_CLI)
    if terminal is not None:
        return terminal
    if artifact is not None:
        run.go(Phase.VALIDATE)
        try:
            report = run.validate(artifact)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.CANCELLED:
                return run.cancelled(ResultSource.FRONTIER_CLI)
            return run.fail(exc.info.code, exc.info.message_sanitized, ResultSource.FRONTIER_CLI)
        done = run.finish_validated(artifact, report, ResultSource.FRONTIER_CLI, artifact.model)
        if done is not None:
            return done
        error = run.errors[-1]
    else:
        error = response.error or ErrorInfo.of(ErrorCode.UNKNOWN, "frontier sem artefato nem erro")
        run.errors.append(error)
    if cancel.cancelled:
        return run.cancelled(ResultSource.FRONTIER_CLI)
    if not is_fallback_eligible(error, policy_decision=run.ctx.policy_decision):
        if error.code in (ErrorCode.SETUP_REQUIRED,):
            return run.result(HarnessStatus.SETUP_REQUIRED, ResultSource.SETUP_REQUIRED)
        return run.result(HarnessStatus.FAILED, ResultSource.FRONTIER_CLI)
    return _local_path(run, error)


def _local_path(run: _Run, first_error: ErrorInfo) -> HarnessResult:
    deps, config = run.deps, run.config
    run.go(Phase.DISCOVER)
    t0 = run.clock.monotonic()
    try:
        models = deps.registry.list_models(deadline=run.call_deadline())
    except HarnessError as exc:
        run.errors.append(exc.info)
        models = []
    run.charge(t0)
    if run.cancel.cancelled:
        return run.cancelled()
    if not models:
        return _setup_required(run, models, "nenhum runtime/modelo local disponível")
    inventory = deps.hardware.inventory(refresh=True, deadline=run.call_deadline())  # refresh antes da reserva
    gpu_free = [d.free_mib for d in inventory.devices if d.kind in ("gpu", "unified") and d.free_mib is not None]
    run.free_vram = max(gpu_free) if gpu_free else None
    selection: Optional[Selection] = None
    try:
        run.go(Phase.SELECT)
        try:
            selection = deps.selector.reserve(models, inventory, config)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.RESOURCE_EXHAUSTED:
                return run.fail(exc.info.code, exc.info.message_sanitized)
            run.errors.append(exc.info)
            return _setup_required(run, models, None)
        run.tier_used = selection.tier.value
        return _local_loop(run, selection, inventory, models, first_error)
    finally:
        if selection is not None:
            try:
                deps.selector.release(selection.reservation_id)
            except Exception:
                run.log("reservation_release_failed", reservation_id=selection.reservation_id)


def _setup_required(run: _Run, models: list, message: Optional[str]) -> HarnessResult:
    if message:
        run.errors.append(ErrorInfo.of(ErrorCode.SETUP_REQUIRED, message))
    if run.deps.provisioning is not None:
        try:
            run.suggestions = list(run.deps.provisioning.suggestions(models, run.config.model_requirements,
                                                                     run.errors))
        except Exception:
            run.suggestions = []
    return run.result(HarnessStatus.SETUP_REQUIRED, ResultSource.SETUP_REQUIRED)


def _local_loop(run: _Run, selection: Selection, inventory: Any, models: list,
                first_error: ErrorInfo) -> HarnessResult:
    deps, config = run.deps, run.config
    last_fp = error_fingerprint(first_error)
    previous = first_error if first_error.category is not ErrorCategory.POLICY else None
    last_artifact: Optional[Artifact] = None
    run.go(Phase.LOCAL)
    while True:
        if run.cancel.cancelled:
            return run.cancelled(ResultSource.LOCAL_SUBAGENT if run.local else ResultSource.NONE)
        if run.remaining() <= 0 or not run.budget.try_start_call("local"):
            return run.fail(ErrorCode.BUDGET_EXHAUSTED, "budget esgotado antes da geração local")
        run.local += 1
        run.metric("generation_calls", source="local_subagent")
        local_ctx = dataclasses.replace(run.ctx, previous_error=previous)
        t0 = run.clock.monotonic()
        error: Optional[ErrorInfo] = None
        artifact: Optional[Artifact] = None
        try:
            artifact = deps.local_executor.execute(deps.registry.runtime_for(selection.model), selection.model,
                                                   local_ctx, deadline=run.call_deadline(), cancel=run.cancel)
        except HarnessError as exc:
            error = exc.info
        except Exception as exc:
            error = ErrorInfo.of(ErrorCode.UNKNOWN, f"falha local: {type(exc).__name__}")
        sem_geracao = bool(artifact is None and error and error.code in FALHAS_SEM_GERACAO)
        run.charge(t0, debit=not sem_geracao)
        if sem_geracao:
            run.budget.refund_call()
        run.attempt(ResultSource.LOCAL_SUBAGENT, selection.model.model_id, t0, artifact=artifact, error=error, cost_usd=0.0)
        run.costs.append(0.0)  # runtime local: sem custo monetário
        if run.cancel.cancelled or (error and error.code is ErrorCode.CANCELLED):
            return run.cancelled(ResultSource.LOCAL_SUBAGENT)
        provider = selection.model.key
        if error is not None and error.code is ErrorCode.PROVIDER_REFUSAL:
            run.go(Phase.CLASSIFY)
            hard = RefusalAssessment(True, 1.0, EvidenceCode.STRUCTURED_REFUSAL, DETECTOR_FALLBACK_VERSION, provider)
            return run.await_choice(hard, provider, error.message_sanitized, ResultSource.LOCAL_SUBAGENT)
        if error is not None and error.category is ErrorCategory.POLICY:
            status = HarnessStatus.REVIEW_REQUIRED if error.code is ErrorCode.POLICY_AMBIGUOUS \
                else HarnessStatus.POLICY_BLOCKED
            run.errors.append(error)
            return run.result(status, ResultSource.LOCAL_SUBAGENT)
        if artifact is not None:
            last_artifact = artifact
            terminal, art = run.classify(FrontierResponse(artifact, None, run.ctx.policy_decision, None, {}),
                                         provider, ResultSource.LOCAL_SUBAGENT)
            if terminal is not None:
                return terminal
            run.go(Phase.VALIDATE)
            try:
                report = run.validate(art)  # type: ignore[arg-type]
            except HarnessError as exc:
                if exc.info.code is ErrorCode.CANCELLED:
                    return run.cancelled(ResultSource.LOCAL_SUBAGENT)
                return run.fail(exc.info.code, exc.info.message_sanitized, ResultSource.LOCAL_SUBAGENT)
            done = run.finish_validated(art, report, ResultSource.LOCAL_SUBAGENT, selection.model.model_id)  # type: ignore
            if done is not None:
                return done
            error = run.errors[-1]
        else:
            run.errors.append(error)  # type: ignore[arg-type]
        assert error is not None
        fp = error_fingerprint(error)
        material = fp != last_fp
        last_fp = fp
        if error.code is ErrorCode.RESOURCE_EXHAUSTED:
            report_oom = getattr(deps.selector, "report_oom", None)
            if callable(report_oom):
                report_oom(selection, inventory)
        decision = deps.retry_policy.decide(error, local_attempts=run.local, max_retries=config.max_retries,
                                            remaining_s=run.remaining(), material_change=material)
        run.log("retry_decision", retry=decision.retry, delay_s=decision.delay_s, error_code=error.code.value,
                local_attempts=run.local)
        if not decision.retry or not is_fallback_eligible(error, policy_decision=run.ctx.policy_decision):
            return _decision_path(run, last_artifact)
        run.go(Phase.RETRY)
        t0 = run.clock.monotonic()
        if not wait_backoff(decision.delay_s, run.clock, run.cancel):
            return run.cancelled(ResultSource.LOCAL_SUBAGENT)
        run.charge(t0)
        previous = error if error.category is not ErrorCategory.POLICY else None
        if error.code is ErrorCode.RESOURCE_EXHAUSTED:
            run.go(Phase.SELECT)
            deps.selector.release(selection.reservation_id)
            inventory = deps.hardware.inventory(refresh=True, deadline=run.call_deadline())
            try:
                selection = deps.selector.reserve(models, inventory, config)
            except HarnessError as exc:
                run.errors.append(exc.info)
                return run.result(HarnessStatus.FAILED, ResultSource.LOCAL_SUBAGENT)
            run.tier_used = selection.tier.value
        run.go(Phase.LOCAL)


def _decision_path(run: _Run, last_artifact: Optional[Artifact]) -> HarnessResult:
    deps = run.deps
    if deps.decision_engine_hook is None:
        return run.result(HarnessStatus.FAILED, ResultSource.LOCAL_SUBAGENT)
    run.go(Phase.DECISION)
    validator = deps.validator_registry.resolve(run.config.validator_mode, run.config.validator_id)
    restante = run.remaining()
    request = DecisionRequest(run.ctx, last_artifact, tuple(run.errors), run.frontier + run.local,
                              None if restante == float("inf") else restante, run.ctx.policy_decision)
    runner = DecisionHookRunner(deps.decision_engine_hook, clock=run.clock, logger=deps.logger)
    try:
        outcome = runner.invoke(request, validator=validator, budget=run.budget, refusal_signal=RefusalSignal.NONE,
                                deadline=run.call_deadline(), cancel=run.cancel)
    except HarnessError as exc:
        if exc.info.code is ErrorCode.CANCELLED:
            return run.cancelled(ResultSource.DECISION_ENGINE)
        raise
    if not outcome.invoked:
        if outcome.error:
            run.errors.append(outcome.error)
        return run.result(HarnessStatus.FAILED, ResultSource.LOCAL_SUBAGENT)
    run.decision = 1
    run.attempts.append({"source": ResultSource.DECISION_ENGINE, "model": outcome.artifact.model if outcome.artifact
                         else None, "outcome": "artifact" if outcome.artifact else "error",
                         "error_code": outcome.error.code.value if outcome.error else None,
                         "validation_errors": (), "duration_ms": 0})
    run.metric("generation_calls", source="decision_engine")
    run.go(Phase.CLASSIFY)
    if outcome.error is not None or outcome.artifact is None or outcome.report is None:
        if outcome.report is not None:
            run.validation_errors.extend(outcome.report.errors)
        if outcome.error:
            run.errors.append(outcome.error)
        return run.result(HarnessStatus.FAILED, ResultSource.DECISION_ENGINE)
    run.go(Phase.VALIDATE)
    done = run.finish_validated(outcome.artifact, outcome.report, ResultSource.DECISION_ENGINE,
                                outcome.artifact.model)
    return done if done is not None else run.result(HarnessStatus.FAILED, ResultSource.DECISION_ENGINE)


# ---------------------------------------------------------------------------
# Escolha explícita
# ---------------------------------------------------------------------------
def _choice_failure(request_id: str, code: ErrorCode, message: str, *, parent: Optional[str] = None,
                    choice_id: Optional[str] = None, status: HarnessStatus = HarnessStatus.FAILED) -> HarnessResult:
    return HarnessResult(request_id, status, ResultSource.NONE, errors=(ErrorInfo.of(code, message),),
                         parent_request_id=parent, choice_id=choice_id if parent else None)


def cancel_choice(choice_id: str, deps: HarnessDependencies) -> bool:
    """Cancelamento revoga a escolha pendente (nenhuma chamada filha posterior)."""
    return bool(deps.choice_store and deps.choice_store.cancel(choice_id))


def resume_with_choice(choice: UserChoice, deps: HarnessDependencies, *,
                       cancel_token: Optional[CancelToken] = None) -> HarnessResult:
    """Valida o registro persistido e executa no máximo UMA consulta filha."""
    cancel = cancel_token or CancelToken()
    rid = "choice-" + choice.choice_id
    store = deps.choice_store
    if store is None or deps.authenticator is None:
        return _choice_failure(rid, ErrorCode.SETUP_REQUIRED, "armazenamento/autenticação de escolhas não configurados")
    stored = store.get(choice.choice_id)
    if stored is None:
        return _choice_failure(rid, ErrorCode.CHOICE_INVALID, "escolha desconhecida")
    req = stored.request
    parent_id = req.parent_request_id
    child_id = f"{parent_id}.{choice.choice_id}"
    try:
        authorized = bool(deps.authenticator.authorize(choice, req))
    except Exception:
        authorized = False
    if not authorized or (req.owner_actor_id is not None and choice.actor_id != req.owner_actor_id):
        deps.metrics.increment("choices_rejected", {"reason": "unauthorized"})
        return _choice_failure(child_id, ErrorCode.CHOICE_UNAUTHORIZED, "usuário não autorizado para esta solicitação",
                               parent=parent_id, choice_id=choice.choice_id)

    fail = lambda code, msg, status=HarnessStatus.FAILED: _choice_failure(  # noqa: E731
        child_id, code, msg, parent=parent_id, choice_id=choice.choice_id, status=status)
    # 1) Replay ou outra escolha sobre uma decisão já registrada.
    current = store.get(choice.choice_id) or stored
    if current.state == "consumed":
        if _same_decision(current, choice):
            if current.child_result is not None:
                return current.child_result  # replay idempotente: nenhuma nova chamada
        else:
            return fail(ErrorCode.CHOICE_CONSUMED, "a decisão já foi registrada com outra escolha; "
                        "o resultado original continua valendo")
    else:
        # 2) Validações FORA da chave de idempotência: uma tentativa inválida
        #    não pode ficar memorizada e bloquear a escolha válida seguinte.
        problem = _validate_choice(choice, current, deps, cancel)
        if problem is not None:
            return fail(*problem)
    target_cfg = stored.config.target(choice.selected_target or "") \
        if choice.action is ChoiceAction.CONSULT_OTHER else None

    def run_choice() -> HarnessResult:
        return _consume_and_run(choice, stored, target_cfg, deps, cancel, child_id)
    result = deps.idempotency.run_once("choice:" + choice.choice_id, run_choice) \
        if deps.idempotency is not None else run_choice()
    # 3) Confirmações concorrentes DIFERENTES: só a que consumiu recebe o resultado.
    final = store.get(choice.choice_id)
    if final is not None and final.state == "consumed" and not _same_decision(final, choice):
        return fail(ErrorCode.CHOICE_CONSUMED, "outra escolha foi registrada antes desta")
    return result


def _same_decision(stored: StoredChoice, choice: UserChoice) -> bool:
    target = choice.selected_target if choice.action is ChoiceAction.CONSULT_OTHER else None
    return (stored.decided_by == choice.actor_id and stored.decided_action == choice.action.value
            and stored.decided_target == target)


def _validate_choice(choice: UserChoice, current: StoredChoice, deps: HarnessDependencies,
                     cancel: CancelToken) -> Optional[tuple]:
    """(código, mensagem[, status]) do problema, ou None se a escolha é válida."""
    req, config, ctx = current.request, current.config, current.context
    if current.state in ("cancelled", "expired"):
        return (ErrorCode.CHOICE_EXPIRED if current.state == "expired" else ErrorCode.CHOICE_INVALID,
                f"escolha {current.state}")
    if choice.choice_id != req.choice_id:
        return ErrorCode.CHOICE_INVALID, "choice_id divergente"
    if deps.clock.now() > req.expires_at:
        expire = getattr(deps.choice_store, "expire", None)
        if callable(expire):
            expire(choice.choice_id)
        return ErrorCode.CHOICE_EXPIRED, "escolha expirada; timeout nunca equivale a aceite"
    if cancel.cancelled:
        return ErrorCode.CANCELLED, "cancelado", HarnessStatus.CANCELLED
    if choice_digests(ctx) != (req.request_digest, req.context_digest, req.constraints_digest):
        return ErrorCode.CHOICE_CONTEXT_MISMATCH, "contexto alterado desde a apresentação"
    if choice.action is ChoiceAction.CONSULT_OTHER and (
            req.target(choice.selected_target) is None or config.target(choice.selected_target or "") is None):
        return ErrorCode.CHOICE_TARGET_UNKNOWN, "destino não oferecido pela configuração confiável"
    if ctx.policy_decision is not PolicyDecision.CLEAR:
        return ErrorCode.POLICY_BLOCKED, "bloqueio do produto não é removido por escolha", HarnessStatus.POLICY_BLOCKED
    return None


def _consume_and_run(choice: UserChoice, stored: StoredChoice, target_cfg: Optional[ChoiceTargetConfig],
                     deps: HarnessDependencies, cancel: CancelToken, child_id: str) -> HarnessResult:
    store = deps.choice_store
    assert store is not None
    parent_id = stored.request.parent_request_id
    fail = lambda code, msg, status=HarnessStatus.FAILED: _choice_failure(  # noqa: E731
        child_id, code, msg, parent=parent_id, choice_id=choice.choice_id, status=status)
    target = choice.selected_target if choice.action is ChoiceAction.CONSULT_OTHER else None
    outcome = store.consume(choice.choice_id, actor_id=choice.actor_id, action=choice.action.value, target=target)
    if not outcome.won:
        s = outcome.stored
        if s is not None and s.child_result is not None and _same_decision(s, choice):
            return s.child_result
        return fail(ErrorCode.CHOICE_CONSUMED, "escolha já utilizada")
    deps.metrics.increment("choices", {"action": choice.action.value})
    deps.logger.log("user_choice", correlation_id=parent_id, kind="choice", choice_id=choice.choice_id,
                    action=choice.action.value, target_id=target)
    if choice.action is not ChoiceAction.CONSULT_OTHER:
        # Encerrar ou reformular: solicitação encerrada; reformulação é outro pedido.
        res = HarnessResult(child_id, HarnessStatus.CANCELLED, ResultSource.NONE, parent_request_id=parent_id,
                            choice_id=choice.choice_id,
                            errors=(ErrorInfo.of(ErrorCode.CANCELLED, f"usuário escolheu {choice.action.value}"),))
        store.complete(choice.choice_id, res)
        return res
    assert target_cfg is not None
    result = _child_consult(choice, stored, target_cfg, deps, cancel, child_id)
    store.complete(choice.choice_id, result)
    return result


def _child_consult(choice: UserChoice, stored: StoredChoice, target: ChoiceTargetConfig, deps: HarnessDependencies,
                   cancel: CancelToken, child_id: str) -> HarnessResult:
    req, config, parent = stored.request, stored.config, stored.context
    child_ctx = dataclasses.replace(
        parent, request_id=child_id, previous_error=None, parent_request_id=parent.request_id,
        choice_id=choice.choice_id,
        provenance={**parent.provenance, "origin": "user_choice", "parent_request_id": parent.request_id,
                    "choice_id": choice.choice_id, "target_id": target.target_id})
    conversation = req.conversation_id or parent.request_id
    run = _Run(child_ctx, config, deps, _budget_for(deps, conversation, config), cancel, mode="child",
               conversation_id=conversation, actor_id=choice.actor_id)
    source = ResultSource.FRONTIER_CLI if target.kind == "frontier_cli" else ResultSource.LOCAL_SUBAGENT
    if deps.policy_evaluator is not None:
        try:
            decision = PolicyDecision(deps.policy_evaluator.evaluate(child_ctx))
        except Exception:
            decision = PolicyDecision.AMBIGUOUS
        if decision is not PolicyDecision.CLEAR:
            run.ctx = dataclasses.replace(run.ctx, policy_decision=decision)
            return run.fail(ErrorCode.POLICY_BLOCKED if decision is PolicyDecision.BLOCKED
                            else ErrorCode.POLICY_AMBIGUOUS, "regras do produto se aplicam à consulta filha",
                            status=HarnessStatus.POLICY_BLOCKED if decision is PolicyDecision.BLOCKED
                            else HarnessStatus.REVIEW_REQUIRED)
    if deps.target_router is None:
        return run.fail(ErrorCode.SETUP_REQUIRED, "roteador de destinos não configurado",
                        status=HarnessStatus.SETUP_REQUIRED)
    if not run.budget.try_start_call("child", expected_cost_usd=target.cost_per_call_usd):
        return run.fail(ErrorCode.BUDGET_EXHAUSTED, "budget da conversa esgotado; consulta filha não executada")
    run.go(Phase.CHILD_CONSULT, choice_validated=True)
    run.frontier += 1
    run.metric("generation_calls", source="child_" + target.kind)
    provider = _target_provider(target, config)
    t0 = run.clock.monotonic()
    try:
        response = deps.target_router.consult(target, child_ctx, deadline=run.call_deadline(), cancel=cancel)
    except HarnessError as exc:
        response = FrontierResponse(None, exc.info, PolicyDecision.CLEAR, None, {})
    except Exception as exc:
        response = FrontierResponse(None, ErrorInfo.of(ErrorCode.UNKNOWN, f"falha no destino: {type(exc).__name__}"),
                                    PolicyDecision.CLEAR, None, {})
    sem_geracao = bool(response.artifact is None and response.error and response.error.code in FALHAS_SEM_GERACAO)
    run.charge(t0, debit=not sem_geracao)
    if sem_geracao:
        run.budget.refund_call()
    cost = response.cost_usd if response.cost_usd is not None else target.cost_per_call_usd
    run.attempt(source, response.artifact.model if response.artifact else target.model_id, t0,
                artifact=response.artifact, error=response.error, cost_usd=cost)
    run.costs.append(cost)
    run.budget.record_cost(cost, debit=not sem_geracao)
    terminal, artifact = run.classify(response, provider, source)
    if terminal is not None:
        return terminal
    if artifact is None:
        run.errors.append(response.error or ErrorInfo.of(ErrorCode.UNKNOWN, "destino sem artefato"))
        return run.result(HarnessStatus.FAILED, source)  # sem troca automática de destino
    run.go(Phase.VALIDATE)
    report = run.validate(artifact)
    done = run.finish_validated(artifact, report, source, artifact.model or target.model_id)
    return done if done is not None else run.result(HarnessStatus.FAILED, source)


__all__ = ["execute_harness", "resume_with_choice", "cancel_choice", "choice_digests"]
