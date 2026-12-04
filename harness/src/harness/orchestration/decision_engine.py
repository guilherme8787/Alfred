"""Interface do Decision Engine (ORC-03).

Hook do próprio chamador, invocado no máximo uma vez, somente após
esgotamento técnico e dentro do budget. A saída passa pelo mesmo validador.
O hook não altera permissões nem política e nunca é usado para resolver uma
recusa ou confirmar escolha no lugar do usuário: com policy != clear ou sinal
de recusa, há zero invocações.
"""
from __future__ import annotations

import dataclasses
import threading
from typing import Optional

from harness.contracts.errors import (
    ErrorCode, ErrorInfo, HarnessError, PolicyDecision, RefusalSignal, ResultSource,
)
from harness.contracts.protocols import Budget, CancelToken, Clock, DecisionEngine, NullLogger, StructuredLogger, \
    SystemClock, Validator
from harness.contracts.result import Artifact, DecisionRequest, DecisionResponse, ValidationReport


@dataclasses.dataclass(frozen=True)
class DecisionOutcome:
    invoked: bool
    artifact: Optional[Artifact] = None
    report: Optional[ValidationReport] = None
    error: Optional[ErrorInfo] = None
    reason: str = ""


class DecisionHookRunner:
    def __init__(self, hook: Optional[DecisionEngine], *, clock: Optional[Clock] = None,
                 logger: Optional[StructuredLogger] = None) -> None:
        self.hook = hook
        self.clock = clock or SystemClock()
        self.logger = logger or NullLogger()
        self.invocations = 0
        self._lock = threading.Lock()

    def invoke(self, request: DecisionRequest, *, validator: Validator, budget: Budget,
               refusal_signal: RefusalSignal, deadline: float, cancel: CancelToken) -> DecisionOutcome:
        cid = request.context.request_id
        cancel.raise_if_cancelled()
        if self.hook is None:
            return DecisionOutcome(False, reason="hook ausente")
        if request.policy_decision is not PolicyDecision.CLEAR or \
                request.context.policy_decision is not PolicyDecision.CLEAR:
            return DecisionOutcome(False, reason="política bloqueada/ambígua: decisor não é invocado")
        if RefusalSignal(refusal_signal) is not RefusalSignal.NONE:
            return DecisionOutcome(False, reason="recusa exige escolha explícita do usuário, não decisor")
        with self._lock:
            if self.invocations >= 1:
                return DecisionOutcome(False, reason="decisor já invocado nesta solicitação")
            if budget.remaining_s() <= 0 or not budget.try_start_call("decision"):
                return DecisionOutcome(False, error=ErrorInfo.of(ErrorCode.BUDGET_EXHAUSTED, "sem budget para decisor"),
                                       reason="budget esgotado")
            self.invocations += 1
        local_deadline = min(deadline, self.clock.monotonic() + budget.remaining_s())
        start = self.clock.monotonic()
        try:
            response = self.hook.decide(request, deadline=local_deadline, cancel=cancel)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.CANCELLED or cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "decisor cancelado") from None
            return self._done(cid, start, budget, DecisionOutcome(True, error=exc.info, reason="erro do decisor"))
        except Exception as exc:
            if cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "decisor cancelado") from None
            return self._done(cid, start, budget, DecisionOutcome(
                True, error=ErrorInfo.of(ErrorCode.UNKNOWN, f"exceção no decisor: {type(exc).__name__}"),
                reason="exceção"))
        if cancel.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "decisor cancelado")
        if self.clock.monotonic() > local_deadline:
            return self._done(cid, start, budget, DecisionOutcome(
                True, error=ErrorInfo.of(ErrorCode.TIMEOUT, "decisor excedeu o deadline"), reason="timeout"))
        if not isinstance(response, DecisionResponse):
            return self._done(cid, start, budget, DecisionOutcome(
                True, error=ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "decisor retornou tipo inválido"),
                reason="resposta inválida (decisor não confirma escolhas nem altera política)"))
        if response.error is not None:
            return self._done(cid, start, budget, DecisionOutcome(True, error=response.error, reason="erro reportado"))
        art = response.artifact
        if art is None or art.request_id != cid or not art.content.strip():
            return self._done(cid, start, budget, DecisionOutcome(
                True, error=ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "artefato do decisor ausente ou de outra solicitação"),
                reason="artefato inválido"))
        art = dataclasses.replace(art, producer=ResultSource.DECISION_ENGINE)
        report = validator.validate(art, deadline=deadline, cancel=cancel)  # mesmo validador
        error = None if report.passed else ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "; ".join(report.errors)[:300])
        return self._done(cid, start, budget, DecisionOutcome(True, art, report, error, "validado" if report.passed
                                                              else "reprovado na validação"))

    def _done(self, cid: str, start: float, budget: Budget, outcome: DecisionOutcome) -> DecisionOutcome:
        budget.charge_time(self.clock.monotonic() - start)
        self.logger.log("decision_hook", correlation_id=cid, kind="generation", source="decision_engine",
                        invoked=outcome.invoked, validated=bool(outcome.report and outcome.report.passed),
                        level=outcome.report.level.value if outcome.report else None,
                        error_code=outcome.error.code.value if outcome.error else None)
        return outcome


__all__ = ["DecisionHookRunner", "DecisionOutcome"]
