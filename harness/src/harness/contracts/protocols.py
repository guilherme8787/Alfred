"""Interfaces dos componentes, injeção de dependências e primitivas (FND-04).

Protocols tipados com deadline (monotônico) e CancelToken. Nenhum adapter
concreto é importado aqui; as implementações de I/O padrão (relógio do
sistema, transporte HTTP sem proxy nem redirect) são injetáveis e
substituíveis por fakes.
"""
from __future__ import annotations

import dataclasses
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple, \
    runtime_checkable

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, ModelRequirements
from harness.contracts.errors import (
    ErrorCode, ErrorInfo, HarnessError, PolicyDecision, ValidatorMode,
)
from harness.contracts.result import (
    Artifact, DecisionRequest, DecisionResponse, FrontierResponse, HardwareInventory, HarnessResult,
    ModelDescriptor, ProcessResult, RefusalAssessment, Selection, SubtaskContext, UserChoice,
    UserChoiceRequest, ValidationReport,
)


# ---------------------------------------------------------------------------
# Cancelamento e relógio
# ---------------------------------------------------------------------------
class CancelToken:
    """Token de cancelamento thread-safe com callbacks (ex.: matar processo)."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: List[Callable[[], None]] = []
        self.reason: Optional[str] = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self, reason: str = "cancelled") -> None:
        with self._lock:
            if self._event.is_set():
                return
            self.reason = reason
            self._event.set()
            callbacks, self._callbacks = self._callbacks, []
        for cb in callbacks:
            try:
                cb()
            except Exception:  # callbacks de limpeza não podem impedir o cancelamento
                pass

    def on_cancel(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Registra callback; executa imediatamente se já cancelado. Retorna remoção."""
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)

                def remove() -> None:
                    with self._lock:
                        if callback in self._callbacks:
                            self._callbacks.remove(callback)
                return remove
        callback()
        return lambda: None

    def wait(self, timeout: Optional[float]) -> bool:
        return self._event.wait(timeout)

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "operação cancelada")


@runtime_checkable
class Clock(Protocol):
    def monotonic(self) -> float: ...
    def now(self) -> datetime: ...
    def sleep(self, seconds: float, cancel: Optional[CancelToken] = None) -> bool: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float, cancel: Optional[CancelToken] = None) -> bool:
        """Dorme; retorna False se cancelado antes do fim."""
        if seconds <= 0:
            return not (cancel and cancel.cancelled)
        if cancel is None:
            time.sleep(seconds)
            return True
        return not cancel.wait(seconds)


class ManualClock:
    """Relógio determinístico para testes; sleep avança o tempo."""

    def __init__(self, start: float = 1000.0, wall: Optional[datetime] = None) -> None:
        self._t = start
        self._wall0 = wall or datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        self._start = start
        self._lock = threading.Lock()
        self.sleeps: List[float] = []

    def monotonic(self) -> float:
        with self._lock:
            return self._t

    def now(self) -> datetime:
        with self._lock:
            return self._wall0 + timedelta(seconds=self._t - self._start)

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._t += seconds

    def sleep(self, seconds: float, cancel: Optional[CancelToken] = None) -> bool:
        if cancel is not None and cancel.cancelled:
            return False
        self.sleeps.append(seconds)
        self.advance(max(0.0, seconds))
        return not (cancel is not None and cancel.cancelled)


def remaining_s(deadline: float, clock: Clock) -> float:
    return max(0.0, deadline - clock.monotonic())


def ensure_time_left(deadline: float, clock: Clock, cancel: Optional[CancelToken] = None) -> float:
    """Cancelamento tem precedência sobre timeout; ambos distinguíveis."""
    if cancel is not None:
        cancel.raise_if_cancelled()
    left = remaining_s(deadline, clock)
    if left <= 0:
        raise HarnessError.of(ErrorCode.TIMEOUT, "deadline excedido")
    return left


# ---------------------------------------------------------------------------
# I/O injetável: processos e HTTP
# ---------------------------------------------------------------------------
@runtime_checkable
class ProcessRunner(Protocol):
    def run(self, argv: Sequence[str], *, stdin: bytes, cwd: Optional[str], env: Optional[Mapping[str, str]],
            deadline: float, cancel: CancelToken, max_output_bytes: int) -> ProcessResult: ...


@dataclasses.dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes
    truncated: bool = False
    aborted: bool = False


@runtime_checkable
class HttpTransport(Protocol):
    def request(self, method: str, url: str, *, headers: Mapping[str, str], body: Optional[bytes],
                timeout_s: float, cancel: CancelToken, max_bytes: int,
                on_line: Optional[Callable[[bytes], bool]] = None) -> HttpResponse: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # nunca seguir para outro host
        return None


class UrllibHttpTransport:
    """Transporte HTTP stdlib: sem proxy do ambiente, sem redirect, leitura limitada.

    on_line recebe cada linha (NDJSON/SSE) e pode retornar False para abortar.
    Erros de rede viram HarnessError(timeout|unavailable|cancelled).
    """

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def request(self, method: str, url: str, *, headers: Mapping[str, str], body: Optional[bytes],
                timeout_s: float, cancel: CancelToken, max_bytes: int,
                on_line: Optional[Callable[[bytes], bool]] = None) -> HttpResponse:
        cancel.raise_if_cancelled()
        if timeout_s <= 0:
            raise HarnessError.of(ErrorCode.TIMEOUT, "sem tempo para requisição HTTP")
        req = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        resp = None
        try:
            try:
                resp = self._opener.open(req, timeout=timeout_s)
                status = resp.status
            except urllib.error.HTTPError as exc:
                resp, status = exc, exc.code
            closer = cancel.on_cancel(lambda: _safe_close(resp))
            try:
                return self._read(resp, status, cancel, max_bytes, on_line)
            finally:
                closer()
        except HarnessError:
            raise
        except (socket.timeout, TimeoutError):
            raise HarnessError.of(ErrorCode.TIMEOUT, "timeout HTTP") from None
        except (urllib.error.URLError, ConnectionError, OSError, ValueError) as exc:
            if cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "requisição cancelada") from None
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise HarnessError.of(ErrorCode.TIMEOUT, "timeout HTTP") from None
            raise HarnessError.of(ErrorCode.UNAVAILABLE, f"endpoint indisponível: {type(exc).__name__}") from None
        finally:
            _safe_close(resp)

    @staticmethod
    def _read(resp: Any, status: int, cancel: CancelToken, max_bytes: int,
              on_line: Optional[Callable[[bytes], bool]]) -> HttpResponse:
        headers = {k.lower(): v for k, v in (resp.headers.items() if resp.headers else [])}
        chunks: List[bytes] = []
        total = 0
        truncated = aborted = False
        while True:
            if cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "requisição cancelada")
            line = resp.readline(65536) if on_line else resp.read(65536)
            if not line:
                break
            if total + len(line) > max_bytes:
                chunks.append(line[: max_bytes - total])
                truncated = True
                break
            total += len(line)
            chunks.append(line)
            if on_line is not None and on_line(line) is False:
                aborted = True
                break
        return HttpResponse(status, headers, b"".join(chunks), truncated, aborted)


def _safe_close(resp: Any) -> None:
    try:
        if resp is not None:
            resp.close()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Componentes (assinaturas de referência de CONTRACTS.md + extensão 1.1)
# ---------------------------------------------------------------------------
@runtime_checkable
class FrontierAdapter(Protocol):
    def run(self, context: SubtaskContext, *, deadline: float, cancel: CancelToken) -> FrontierResponse: ...


@runtime_checkable
class HardwareProvider(Protocol):
    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory: ...


@runtime_checkable
class RuntimeAdapter(Protocol):
    def list_models(self, *, deadline: float) -> list[ModelDescriptor]: ...
    def generate(self, model: ModelDescriptor, context: SubtaskContext, *, deadline: float,
                 cancel: CancelToken) -> Artifact: ...


@runtime_checkable
class ModelRegistry(Protocol):
    def list_models(self, *, deadline: float) -> list[ModelDescriptor]: ...
    def runtime_for(self, model: ModelDescriptor) -> RuntimeAdapter: ...


@runtime_checkable
class ModelSelector(Protocol):
    def reserve(self, models: list[ModelDescriptor], inventory: HardwareInventory,
                config: HarnessConfig) -> Selection: ...
    def release(self, reservation_id: str) -> None: ...


@runtime_checkable
class LocalExecutor(Protocol):
    def execute(self, runtime: RuntimeAdapter, model: ModelDescriptor, context: SubtaskContext, *,
                deadline: float, cancel: CancelToken) -> Artifact: ...


@runtime_checkable
class Validator(Protocol):
    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport: ...


@runtime_checkable
class ValidatorRegistry(Protocol):
    def resolve(self, mode: ValidatorMode, validator_id: Optional[str]) -> Validator: ...


@dataclasses.dataclass(frozen=True)
class RetryDecision:
    retry: bool
    delay_s: float
    reason: str


@runtime_checkable
class RetryPolicy(Protocol):
    def decide(self, error: ErrorInfo, *, local_attempts: int, max_retries: int, remaining_s: float,
               material_change: bool) -> RetryDecision: ...


@runtime_checkable
class DecisionEngine(Protocol):
    def decide(self, request: DecisionRequest, *, deadline: float, cancel: CancelToken) -> DecisionResponse: ...


@runtime_checkable
class RefusalDetector(Protocol):
    """Classifica (subtask, resposta) como dado; não autoriza nem gera alternativa."""

    def assess(self, subtask: str, response_text: str, *, provider_id: str,
               structured: Optional[Mapping[str, Any]], deadline: float, cancel: CancelToken) -> RefusalAssessment: ...


@runtime_checkable
class ClassifierBackend(Protocol):
    """Backend local do classificador semântico (temperature=0, saída limitada)."""

    def complete(self, prompt: str, *, model_id: str, max_tokens: int, deadline: float,
                 cancel: CancelToken) -> str: ...


@runtime_checkable
class PolicyEvaluator(Protocol):
    """Regras aplicáveis do produto. Recusa do fornecedor não entra aqui."""

    def evaluate(self, context: SubtaskContext) -> PolicyDecision: ...


@runtime_checkable
class ProvisioningAdvisor(Protocol):
    def suggestions(self, models: Sequence[ModelDescriptor], requirements: ModelRequirements,
                    errors: Sequence[ErrorInfo]) -> list[str]: ...


@runtime_checkable
class StructuredLogger(Protocol):
    def log(self, event: str, *, correlation_id: str, **fields: Any) -> None: ...


@runtime_checkable
class MetricsSink(Protocol):
    def increment(self, name: str, labels: Optional[Mapping[str, str]] = None, value: int = 1) -> None: ...
    def observe(self, name: str, value: float, labels: Optional[Mapping[str, str]] = None) -> None: ...
    def record_cost(self, usd: Optional[float], labels: Optional[Mapping[str, str]] = None) -> None: ...


class NullLogger:
    def log(self, event: str, *, correlation_id: str, **fields: Any) -> None:
        return None


class NullMetrics:
    def increment(self, name: str, labels: Optional[Mapping[str, str]] = None, value: int = 1) -> None:
        return None

    def observe(self, name: str, value: float, labels: Optional[Mapping[str, str]] = None) -> None:
        return None

    def record_cost(self, usd: Optional[float], labels: Optional[Mapping[str, str]] = None) -> None:
        return None


@runtime_checkable
class Sandbox(Protocol):
    """Execução isolada de testes de artefatos; indisponível => fail closed."""

    def available(self) -> bool: ...
    def run(self, argv: Sequence[str], files: Mapping[str, bytes], *, deadline: float,
            cancel: CancelToken) -> ProcessResult: ...


# --- budget compartilhado e idempotência -----------------------------------
@dataclasses.dataclass(frozen=True)
class BudgetSnapshot:
    calls_used: int
    max_calls: Optional[int]
    seconds_used: float
    total_budget_s: Optional[float]
    cost_usd_known: float
    unknown_cost_calls: int
    max_cost_usd: Optional[float]
    cost_usd_debited: Optional[float] = None
    seconds_debited: Optional[float] = None


@runtime_checkable
class Budget(Protocol):
    def remaining_s(self) -> float: ...
    def try_start_call(self, kind: str, *, expected_cost_usd: Optional[float] = None) -> bool: ...
    def refund_call(self) -> None: ...
    def charge_time(self, seconds: float, *, debit: bool = True) -> None: ...
    def record_cost(self, usd: Optional[float], *, debit: bool = True) -> None: ...
    def snapshot(self) -> BudgetSnapshot: ...


@runtime_checkable
class BudgetLedger(Protocol):
    """Budget por conversa: pai e filhos compartilham o mesmo saldo."""

    def budget_for(self, conversation_id: str, config: HarnessConfig) -> Budget: ...


@runtime_checkable
class IdempotencyStore(Protocol):
    def run_once(self, key: str, fn: Callable[[], HarnessResult],
                 fingerprint: Optional[str] = None) -> HarnessResult: ...


# --- escolha explícita -----------------------------------------------------
CHOICE_STATES = ("pending", "consumed", "cancelled", "expired")


@dataclasses.dataclass(frozen=True)
class StoredChoice:
    """Registro persistido pelo chamador/adapter para resume_with_choice."""

    request: UserChoiceRequest
    context: SubtaskContext
    config: HarnessConfig
    state: str = "pending"
    decided_by: Optional[str] = None
    child_result: Optional[HarnessResult] = None
    decided_action: Optional[str] = None   # ação consumida (para distinguir replay de outra escolha)
    decided_target: Optional[str] = None

    def __post_init__(self) -> None:
        if self.state not in CHOICE_STATES:
            raise ValueError(f"state deve ser um de {CHOICE_STATES}")


@dataclasses.dataclass(frozen=True)
class ConsumeOutcome:
    won: bool
    stored: Optional[StoredChoice]


@runtime_checkable
class ChoiceStore(Protocol):
    def save(self, stored: StoredChoice) -> None: ...
    def get(self, choice_id: str) -> Optional[StoredChoice]: ...
    def consume(self, choice_id: str, *, actor_id: str, action: Optional[str] = None,
                target: Optional[str] = None) -> ConsumeOutcome: ...
    def complete(self, choice_id: str, child_result: HarnessResult) -> None: ...
    def cancel(self, choice_id: str) -> bool: ...


@runtime_checkable
class ChoiceAuthenticator(Protocol):
    """Fonte de autenticação injetada pelo chamador (sem login próprio)."""

    def authorize(self, choice: UserChoice, request: UserChoiceRequest) -> bool: ...


@runtime_checkable
class PresentationAdapter(Protocol):
    def present(self, request: UserChoiceRequest, *, refusal_text: Optional[str]) -> None: ...


@runtime_checkable
class TargetRouter(Protocol):
    """Executa a consulta filha no destino escolhido (configuração confiável)."""

    def consult(self, target: ChoiceTargetConfig, context: SubtaskContext, *, deadline: float,
                cancel: CancelToken) -> FrontierResponse: ...


class ResumeWithChoice(Protocol):
    def __call__(self, choice: UserChoice, deps: "HarnessDependencies") -> HarnessResult: ...


# ---------------------------------------------------------------------------
@dataclasses.dataclass
class HarnessDependencies:
    """Dependências injetadas. Nunca serializadas nem incluídas na configuração."""

    frontier: Optional[FrontierAdapter]  # None = frontier desligado (modo privado/offline): nada sai da máquina
    hardware: HardwareProvider
    registry: ModelRegistry
    selector: ModelSelector
    local_executor: LocalExecutor
    validator_registry: ValidatorRegistry
    retry_policy: RetryPolicy
    refusal_detector: RefusalDetector
    decision_engine_hook: Optional[DecisionEngine] = None
    logger: StructuredLogger = dataclasses.field(default_factory=NullLogger)
    metrics: MetricsSink = dataclasses.field(default_factory=NullMetrics)
    clock: Clock = dataclasses.field(default_factory=SystemClock)
    policy_evaluator: Optional[PolicyEvaluator] = None
    provisioning: Optional[ProvisioningAdvisor] = None
    budget_ledger: Optional[BudgetLedger] = None
    idempotency: Optional[IdempotencyStore] = None
    choice_store: Optional[ChoiceStore] = None
    authenticator: Optional[ChoiceAuthenticator] = None
    presentation_adapter: Optional[PresentationAdapter] = None
    target_router: Optional[TargetRouter] = None

    def __getstate__(self) -> None:
        raise TypeError("HarnessDependencies não é serializável")

    def to_dict(self) -> None:
        raise TypeError("HarnessDependencies contém callbacks e não é serializável")


__all__ = [n for n in dir() if n[:1].isupper() or n in {"remaining_s", "ensure_time_left", "CHOICE_STATES"}]
