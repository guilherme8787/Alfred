"""Máquina de estados do harness (ORC-01), conforme ARCHITECTURE.md + contrato 1.1.

RECEIVED → FRONTIER → CLASSIFY → (VALIDATE | DISCOVER | terminais | espera).
Guardas:
* DISCOVER/SELECT/LOCAL/RETRY/DECISION exigem policy_decision=clear e
  refusal_signal=none (bloqueio, ambiguidade ou recusa => zero local/decisor).
* CHILD_CONSULT (consulta filha à IA escolhida) exige escolha explícita
  autenticada e válida; nunca a partir de bloqueio do produto.
* Estados terminais são imutáveis; CANCELLED é alcançável de qualquer estado
  não terminal e nunca leva a RETRY.
* Em modo ``child`` não há fallback local/decisor: o destino aprovado não muda
  sem nova escolha.
"""
from __future__ import annotations

import enum
import threading
from typing import Dict, FrozenSet, List, Mapping, Optional, Tuple

from harness.contracts.errors import ErrorCode, HarnessError, HarnessStatus, PolicyDecision, RefusalSignal


class Phase(str, enum.Enum):
    RECEIVED = "received"
    FRONTIER = "frontier"
    CHILD_CONSULT = "child_consult"
    CLASSIFY = "classify"
    VALIDATE = "validate"
    DISCOVER = "discover"
    SELECT = "select"
    LOCAL = "local"
    RETRY = "retry"
    DECISION = "decision"
    AWAITING_USER_CHOICE = "awaiting_user_choice"
    # terminais
    SUCCESS = "success"
    PRODUCED_UNCHECKED = "produced_unchecked"
    POLICY_BLOCKED = "policy_blocked"
    REVIEW_REQUIRED = "review_required"
    SETUP_REQUIRED = "setup_required"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CHOICE_CLOSED = "choice_closed"


P = Phase
TERMINAL: FrozenSet[Phase] = frozenset({P.SUCCESS, P.PRODUCED_UNCHECKED, P.POLICY_BLOCKED, P.REVIEW_REQUIRED,
                                        P.SETUP_REQUIRED, P.FAILED, P.CANCELLED, P.CHOICE_CLOSED})
FALLBACK_PHASES: FrozenSet[Phase] = frozenset({P.DISCOVER, P.SELECT, P.LOCAL, P.RETRY, P.DECISION})

TRANSITIONS: Mapping[Phase, FrozenSet[Phase]] = {
    P.RECEIVED: frozenset({P.FRONTIER, P.CHILD_CONSULT, P.POLICY_BLOCKED, P.REVIEW_REQUIRED, P.FAILED, P.CANCELLED}),
    P.FRONTIER: frozenset({P.CLASSIFY, P.FAILED, P.CANCELLED}),
    P.CHILD_CONSULT: frozenset({P.CLASSIFY, P.FAILED, P.CANCELLED}),
    P.CLASSIFY: frozenset({P.VALIDATE, P.DISCOVER, P.RETRY, P.DECISION, P.POLICY_BLOCKED, P.REVIEW_REQUIRED,
                           P.AWAITING_USER_CHOICE, P.SETUP_REQUIRED, P.FAILED, P.CANCELLED}),
    P.VALIDATE: frozenset({P.SUCCESS, P.PRODUCED_UNCHECKED, P.DISCOVER, P.RETRY, P.DECISION, P.FAILED,
                           P.CANCELLED}),
    P.DISCOVER: frozenset({P.SELECT, P.SETUP_REQUIRED, P.FAILED, P.CANCELLED}),
    P.SELECT: frozenset({P.LOCAL, P.DECISION, P.SETUP_REQUIRED, P.FAILED, P.CANCELLED}),
    P.LOCAL: frozenset({P.CLASSIFY, P.RETRY, P.DECISION, P.SETUP_REQUIRED, P.FAILED, P.CANCELLED}),
    P.RETRY: frozenset({P.SELECT, P.LOCAL, P.DECISION, P.FAILED, P.CANCELLED}),
    P.DECISION: frozenset({P.CLASSIFY, P.FAILED, P.CANCELLED}),
    P.AWAITING_USER_CHOICE: frozenset({P.CHOICE_CLOSED, P.CANCELLED}),
}
for _t in TERMINAL:
    TRANSITIONS = {**TRANSITIONS, _t: frozenset()}

STATUS_FOR: Mapping[Phase, HarnessStatus] = {
    P.SUCCESS: HarnessStatus.SUCCESS, P.PRODUCED_UNCHECKED: HarnessStatus.PRODUCED_UNCHECKED,
    P.POLICY_BLOCKED: HarnessStatus.POLICY_BLOCKED, P.REVIEW_REQUIRED: HarnessStatus.REVIEW_REQUIRED,
    P.SETUP_REQUIRED: HarnessStatus.SETUP_REQUIRED, P.FAILED: HarnessStatus.FAILED,
    P.CANCELLED: HarnessStatus.CANCELLED, P.AWAITING_USER_CHOICE: HarnessStatus.AWAITING_USER_CHOICE,
    P.CHOICE_CLOSED: HarnessStatus.AWAITING_USER_CHOICE,
}


class InvalidTransition(HarnessError):
    pass


class HarnessStateMachine:
    def __init__(self, *, mode: str = "parent") -> None:
        if mode not in ("parent", "child"):
            raise ValueError("mode deve ser parent ou child")
        self.mode = mode
        self.state = Phase.RECEIVED
        self.history: List[Tuple[Phase, Phase]] = []
        self._lock = threading.Lock()

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    @property
    def waiting(self) -> bool:
        return self.state is Phase.AWAITING_USER_CHOICE

    def check(self, to: Phase, *, policy_decision: PolicyDecision = PolicyDecision.CLEAR,
              refusal_signal: RefusalSignal = RefusalSignal.NONE, choice_validated: bool = False) -> Optional[str]:
        """Motivo da recusa da transição, ou None se permitida."""
        to = Phase(to)
        if self.state in TERMINAL:
            return f"estado terminal {self.state.value} é imutável"
        if to is Phase.CANCELLED:
            return None
        if to not in TRANSITIONS[self.state]:
            return f"transição {self.state.value}→{to.value} não existe"
        if to in FALLBACK_PHASES:
            if self.mode == "child":
                return "consulta filha não muda de destino sem nova escolha"
            if PolicyDecision(policy_decision) is not PolicyDecision.CLEAR:
                return "política bloqueada/ambígua impede geração alternativa"
            if RefusalSignal(refusal_signal) is not RefusalSignal.NONE:
                return "recusa do provedor exige escolha explícita do usuário"
        if to is Phase.FRONTIER and self.mode == "child":
            return "consulta filha usa CHILD_CONSULT"
        if to is Phase.CHILD_CONSULT:
            if self.mode != "child" or not choice_validated:
                return "consulta filha exige escolha explícita autenticada e válida"
            if PolicyDecision(policy_decision) is not PolicyDecision.CLEAR:
                return "bloqueio do produto não é removido por escolha"
        if to is Phase.AWAITING_USER_CHOICE and RefusalSignal(refusal_signal) is RefusalSignal.NONE:
            return "espera exige recusa detectada ou incerta"
        if to is Phase.AWAITING_USER_CHOICE and PolicyDecision(policy_decision) is not PolicyDecision.CLEAR:
            return "bloqueio/ambiguidade do produto têm precedência sobre a espera"
        return None

    def transition(self, to: Phase, **guards: object) -> Phase:
        with self._lock:
            reason = self.check(to, **guards)  # type: ignore[arg-type]
            if reason is not None:
                raise InvalidTransition(HarnessError.of(ErrorCode.INTERNAL_ERROR, reason).info)
            self.history.append((self.state, Phase(to)))
            self.state = Phase(to)
            return self.state

    def status(self) -> Optional[HarnessStatus]:
        return STATUS_FOR.get(self.state)


__all__ = ["Phase", "TERMINAL", "FALLBACK_PHASES", "TRANSITIONS", "STATUS_FOR", "HarnessStateMachine",
           "InvalidTransition"]
