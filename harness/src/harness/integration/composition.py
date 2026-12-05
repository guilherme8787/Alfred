"""Composition root com adapters reais (ORC-05).

Monta HarnessDependencies a partir de HarnessConfig e do diretório de estado.
Nada aqui faz rede, instala modelos ou executa CLIs na construção: adapters só
agem quando execute_harness/resume_with_choice os chamam.
"""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, RuntimeEndpoint
from harness.contracts.errors import CliKind, ErrorCode, ErrorInfo, HarnessError, PolicyDecision, ValidationLevel, \
    ValidatorMode
from harness.contracts.protocols import (
    CancelToken, ClassifierBackend, Clock, DecisionEngine, FrontierAdapter, HarnessDependencies, PolicyEvaluator,
    PresentationAdapter, Sandbox, SystemClock, Validator,
)
from harness.contracts.result import (
    Artifact, EvidenceCode, FrontierResponse, ModelDescriptor, RefusalAssessment, SubtaskContext, UserChoice,
    UserChoiceRequest, ValidationReport,
)
from harness.execution.artifacts import for_validator
from harness.execution.local import LocalSubagentExecutor
from harness.frontier.claude import ClaudeCliAdapter
from harness.frontier.codex import CodexCliAdapter
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import ProcessTreeTerminator, RefusalDetectorPipeline
from harness.hardware.cache import CachedHardwareProvider
from harness.hardware.discovery import default_hardware_provider
from harness.integration.store import FileBudgetLedger, FileChoiceStore, FileIdempotencyStore
from harness.models.reservations import ReservationManager
from harness.models.resolver import ResourceModelSelector
from harness.orchestration.retry import TechnicalRetryPolicy
from harness.runtimes.lmstudio import LMStudioAdapter
from harness.runtimes.ollama import OllamaAdapter, is_remote_model
from harness.runtimes.provisioning import ProvisioningAdvisorImpl
from harness.runtimes.registry import ModelOverride, UnifiedModelRegistry
from harness.runtimes.vllm import VLLMAdapter
from harness.telemetry.logging import JsonLogger
from harness.telemetry.metrics import InMemoryMetrics
from harness.validators.bash import BashSyntaxValidator
from harness.validators.json import JsonValidator
from harness.validators.python import PythonSyntaxValidator
from harness.validators.registry import ValidatorRegistryImpl


class FenceAwareValidator:
    """Prepara o artefato para o modo (remove fence única quando inequívoca) e valida."""

    def __init__(self, mode: ValidatorMode, inner: Validator) -> None:
        self.mode, self.inner = mode, inner

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        try:
            prepared = for_validator(artifact, self.mode)
        except HarnessError as exc:
            return ValidationReport(False, ValidationLevel.SYNTAX, (exc.info.message_sanitized,), self.mode.value, 0)
        return self.inner.validate(prepared, deadline=deadline, cancel=cancel)


def make_runtime_adapter(endpoint: RuntimeEndpoint, clock: Clock):
    if endpoint.runtime == "ollama":
        return OllamaAdapter(endpoint, clock=clock)
    if endpoint.runtime == "lmstudio":
        return LMStudioAdapter(endpoint, clock=clock)
    return VLLMAdapter(endpoint, clock=clock)


class DefaultTargetRouter:
    """Consulta filha ao destino escolhido; uma chamada, sem troca de destino."""

    def __init__(self, config: HarnessConfig, runner: SubprocessRunner, detector: RefusalDetectorPipeline,
                 runtimes: Mapping[str, Any], clock: Clock, *, cwd: Optional[str] = None,
                 frontier_factory: Optional[Any] = None) -> None:
        self.config, self.runner, self.detector, self.runtimes, self.clock = config, runner, detector, runtimes, clock
        self.cwd = cwd
        self.frontier_factory = frontier_factory or (lambda cli: make_frontier(cli, runner, detector, config, cwd))

    def consult(self, target: ChoiceTargetConfig, context: SubtaskContext, *, deadline: float,
                cancel: CancelToken) -> FrontierResponse:
        if target.kind == "frontier_cli":
            # o modelo do destino (ex.: codex gpt-6-luna) vale só para esta consulta filha
            adapter = self.frontier_factory(target.cli, target.model_id) if target.model_id \
                else self.frontier_factory(target.cli)
            return adapter.run(context, deadline=deadline, cancel=cancel)
        endpoint = self.config.endpoint(target.endpoint_id or "")
        runtime = self.runtimes.get(endpoint.endpoint_id)
        if runtime is None:
            return FrontierResponse(None, ErrorInfo.of(ErrorCode.SETUP_REQUIRED, "runtime do destino ausente"),
                                    PolicyDecision.CLEAR, None, {})
        model = ModelDescriptor(endpoint.runtime, endpoint.endpoint_id, target.model_id or "")
        try:
            art = LocalSubagentExecutor(clock=self.clock).execute(runtime, model, context, deadline=deadline,
                                                                  cancel=cancel)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.PROVIDER_REFUSAL:
                a = RefusalAssessment(True, 1.0, EvidenceCode.STRUCTURED_REFUSAL, "orc05-router", model.key)
                return FrontierResponse(None, exc.info, PolicyDecision.CLEAR, a, {},
                                        refusal_presentation=exc.info.message_sanitized)
            return FrontierResponse(None, exc.info, PolicyDecision.CLEAR, None, {})
        return FrontierResponse(art, None, PolicyDecision.CLEAR, None, {}, cost_usd=target.cost_per_call_usd)


def make_frontier(cli: CliKind, runner: SubprocessRunner, detector: RefusalDetectorPipeline, config: HarnessConfig,
                  cwd: Optional[str], executables: Optional[Mapping[str, str]] = None,
                  model: Optional[str] = None) -> FrontierAdapter:
    kind = CliKind(cli)
    cls = ClaudeCliAdapter if kind is CliKind.CLAUDE else CodexCliAdapter
    exe = (executables or {}).get(kind.value) or kind.value
    return cls(runner, detector, executable=exe, cwd=cwd, model=model, max_output_bytes=config.max_output_bytes)


def _no_external_frontier(cli: CliKind, model: Optional[str] = None) -> FrontierAdapter:
    raise HarnessError.of(ErrorCode.POLICY_BLOCKED, "modo privado/offline: destino externo bloqueado")


class TrustedActorAuthenticator:
    """Autoriza somente o ator já verificado pelo canal confiável do chamador.

    A identidade nunca vem do prompt nem da resposta do modelo; solicitação sem
    dono registrado não pode ser confirmada (fail closed).
    """

    def __init__(self, verified_actor_id: Optional[str]) -> None:
        self.verified = verified_actor_id

    def authorize(self, choice: UserChoice, request: UserChoiceRequest) -> bool:
        return bool(self.verified and request.owner_actor_id
                    and hmac.compare_digest(choice.actor_id, self.verified)
                    and hmac.compare_digest(choice.actor_id, request.owner_actor_id))


def build_dependencies(config: HarnessConfig, state_dir: Path, *, verified_actor_id: Optional[str] = None,
                       cwd: Optional[str] = None, clock: Optional[Clock] = None,
                       log_stream: Any = None, model_overrides: Optional[Mapping[str, ModelOverride]] = None,
                       policy_evaluator: Optional[PolicyEvaluator] = None,
                       decision_engine_hook: Optional[DecisionEngine] = None,
                       presentation_adapter: Optional[PresentationAdapter] = None,
                       custom_validators: Optional[Mapping[str, Validator]] = None,
                       executables: Optional[Mapping[str, str]] = None,
                       frontier_enabled: bool = True) -> HarnessDependencies:
    """``frontier_enabled=False`` (modo privado/offline): sem CLI frontier e sem
    destinos com envio externo; modelos remotos nunca entram no fallback local."""
    clock = clock or SystemClock()
    state_dir = Path(state_dir)
    runner = SubprocessRunner(allowed_cwds=[cwd] if cwd else [], terminator=ProcessTreeTerminator(), clock=clock)
    runtimes: Dict[str, Any] = {e.endpoint_id: make_runtime_adapter(e, clock) for e in config.runtime_endpoints}
    backend: Optional[ClassifierBackend] = None
    det_cfg = config.refusal_detector
    if det_cfg.model_id and det_cfg.endpoint_id:
        candidate = runtimes.get(det_cfg.endpoint_id)
        backend = candidate if hasattr(candidate, "complete") else None  # só Ollama implementa o backend
    detector = RefusalDetectorPipeline(det_cfg, backend, clock)
    registry = UnifiedModelRegistry(list(runtimes.values()), overrides=model_overrides,
                                    exclude=lambda m: m.runtime_id == "ollama" and is_remote_model(m.model_id))
    exes = dict(executables or {})
    if not frontier_enabled:
        config = dataclasses.replace(config, choice_targets=tuple(t for t in config.choice_targets
                                                                  if not t.external_send))
    validators = ValidatorRegistryImpl({
        ValidatorMode.JSON: FenceAwareValidator(ValidatorMode.JSON, JsonValidator()),
        ValidatorMode.PYTHON: FenceAwareValidator(ValidatorMode.PYTHON, PythonSyntaxValidator()),
        ValidatorMode.BASH: FenceAwareValidator(ValidatorMode.BASH, BashSyntaxValidator()),
    })
    for vid, validator in (custom_validators or {}).items():
        validators.register(vid, validator)
    return HarnessDependencies(
        frontier=make_frontier(config.cli, runner, detector, config, cwd, exes) if frontier_enabled else None,
        hardware=CachedHardwareProvider(default_hardware_provider(clock), ttl_s=config.resources.inventory_ttl_s,
                                        clock=clock),
        registry=registry,
        selector=ResourceModelSelector(ReservationManager(clock, ttl_s=config.resources.reservation_ttl_s), clock),
        local_executor=LocalSubagentExecutor(clock=clock, max_output_bytes=config.max_output_bytes),
        validator_registry=validators,
        retry_policy=TechnicalRetryPolicy(),
        refusal_detector=detector,
        decision_engine_hook=decision_engine_hook,
        logger=JsonLogger(log_stream, clock),
        metrics=InMemoryMetrics(),
        clock=clock,
        policy_evaluator=policy_evaluator,
        provisioning=ProvisioningAdvisorImpl(registry),
        budget_ledger=FileBudgetLedger(state_dir),
        idempotency=FileIdempotencyStore(state_dir),
        choice_store=FileChoiceStore(state_dir),
        authenticator=TrustedActorAuthenticator(verified_actor_id),
        presentation_adapter=presentation_adapter,
        target_router=DefaultTargetRouter(config, runner, detector, runtimes, clock, cwd=cwd,
                                          frontier_factory=(lambda cli, model=None: make_frontier(
                                              cli, runner, detector, config, cwd, exes, model))
                                          if frontier_enabled else _no_external_frontier),
    )


def sign_assertion(secret: str, *parts: str) -> str:
    """Assinatura HMAC-SHA256 que o chamador confiável (ex.: Alfred Go) anexa ao envelope."""
    msg = "\x1f".join(parts).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


__all__ = ["build_dependencies", "DefaultTargetRouter", "TrustedActorAuthenticator", "FenceAwareValidator",
           "make_frontier", "make_runtime_adapter", "sign_assertion"]
