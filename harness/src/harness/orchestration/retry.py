"""Política de retry, budget da conversa, idempotência e escolha atômica (ORC-02).

* max_retries conta repetições após a primeira chamada local (máx. 1+N).
* Erros transitórios (timeout, unavailable, rate_limit) usam backoff
  exponencial limitado e respeitam Retry-After; a espera é interrompida por
  cancelamento e nunca ultrapassa o budget restante.
* Demais erros recuperáveis só repetem após mudança material (ex.: novo
  feedback, nova seleção); erro igual sem mudança encerra o loop.
* Budget (tempo, chamadas e custo) é da conversa: pai e consultas filhas
  compartilham o saldo. Custo desconhecido é contado como desconhecido, nunca
  como zero.
* Idempotência por chave e consumo atômico de escolhas: replay e
  confirmações concorrentes não criam segunda chamada.
"""
from __future__ import annotations

import dataclasses
import threading
from typing import Callable, Dict, Optional, Tuple

from harness.contracts.config import HarnessConfig
from harness.contracts.errors import ErrorCategory, ErrorCode, ErrorInfo, HarnessError, RECOVERABLE_CODES
from harness.contracts.protocols import (
    BudgetSnapshot, CancelToken, Clock, ConsumeOutcome, RetryDecision, StoredChoice, SystemClock,
)
from harness.contracts.result import HarnessResult

TRANSIENT_CODES = frozenset({ErrorCode.TIMEOUT, ErrorCode.UNAVAILABLE, ErrorCode.RATE_LIMIT})


def error_fingerprint(error: Optional[ErrorInfo]) -> Optional[Tuple[str, str]]:
    return None if error is None else (error.code.value, error.message_sanitized)


class TechnicalRetryPolicy:
    """Implementa RetryPolicy."""

    def __init__(self, *, base_delay_s: float = 1.0, max_delay_s: float = 30.0, multiplier: float = 2.0,
                 jitter: Callable[[float], float] = lambda d: d) -> None:
        if base_delay_s < 0 or max_delay_s < 0 or multiplier < 1:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "parâmetros de backoff inválidos")
        self.base, self.max_delay, self.mult, self.jitter = base_delay_s, max_delay_s, multiplier, jitter

    def decide(self, error: ErrorInfo, *, local_attempts: int, max_retries: int, remaining_s: float,
               material_change: bool) -> RetryDecision:
        if error.category in (ErrorCategory.POLICY, ErrorCategory.CANCELLED):
            return RetryDecision(False, 0.0, "política/cancelamento nunca repetem")
        if not error.recoverable or error.code not in RECOVERABLE_CODES:
            return RetryDecision(False, 0.0, f"{error.code.value} não recuperável")
        if local_attempts >= 1 + max_retries:
            return RetryDecision(False, 0.0, f"limite de {max_retries} repetições atingido")
        if error.code in TRANSIENT_CODES:
            delay = min(self.max_delay, self.base * (self.mult ** max(0, local_attempts - 1)))
            if error.retry_after_s is not None:
                delay = max(delay, error.retry_after_s)
            delay = max(0.0, self.jitter(delay))
            if delay >= remaining_s:
                return RetryDecision(False, delay, "espera excederia o budget restante")
            return RetryDecision(True, delay, f"transitório {error.code.value}")
        if not material_change:
            return RetryDecision(False, 0.0, "mesmo erro sem mudança material")
        if remaining_s <= 0:
            return RetryDecision(False, 0.0, "budget esgotado")
        return RetryDecision(True, 0.0, "mudança material desde a última tentativa")


def wait_backoff(delay_s: float, clock: Clock, cancel: CancelToken) -> bool:
    """Espera interrompível; False se cancelado."""
    if cancel.cancelled:
        return False
    return clock.sleep(delay_s, cancel) and not cancel.cancelled


class ExecutionBudget:
    """Implementa Budget; thread-safe; compartilhado na conversa."""

    def __init__(self, *, total_budget_s: Optional[float], max_calls: Optional[int], max_cost_usd: Optional[float] = None,
                 seconds_used: float = 0.0, calls_used: int = 0, cost_usd_known: float = 0.0,
                 unknown_cost_calls: int = 0, cost_usd_debited: Optional[float] = None,
                 seconds_debited: Optional[float] = None) -> None:
        self.total_budget_s, self.max_calls, self.max_cost_usd = total_budget_s, max_calls, max_cost_usd
        self._seconds, self._calls = seconds_used, calls_used
        self._seconds_debited = seconds_used if seconds_debited is None else seconds_debited
        self._cost, self._unknown = cost_usd_known, unknown_cost_calls
        self._debited = cost_usd_known if cost_usd_debited is None else cost_usd_debited
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, config: HarnessConfig) -> "ExecutionBudget":
        return cls(total_budget_s=config.total_budget_s, max_calls=config.max_calls, max_cost_usd=config.max_cost_usd)

    @classmethod
    def from_snapshot(cls, snap: BudgetSnapshot) -> "ExecutionBudget":
        return cls(total_budget_s=snap.total_budget_s, max_calls=snap.max_calls, max_cost_usd=snap.max_cost_usd,
                   seconds_used=snap.seconds_used, calls_used=snap.calls_used, cost_usd_known=snap.cost_usd_known,
                   unknown_cost_calls=snap.unknown_cost_calls, cost_usd_debited=snap.cost_usd_debited,
                   seconds_debited=snap.seconds_debited)

    def remaining_s(self) -> float:
        with self._lock:
            return float("inf") if self.total_budget_s is None else max(0.0, self.total_budget_s - self._seconds_debited)

    def exhausted_reason(self, expected_cost_usd: Optional[float] = None) -> Optional[str]:
        if self.max_calls is not None and self._calls >= self.max_calls:
            return f"max_calls={self.max_calls} atingido"
        if self.total_budget_s is not None and self.total_budget_s - self._seconds_debited <= 0:
            return "tempo total esgotado"
        if self.max_cost_usd is not None:
            projected = self._debited + (expected_cost_usd or 0.0)
            if projected > self.max_cost_usd or self._debited >= self.max_cost_usd:
                return "limite de custo atingido"
        return None

    def try_start_call(self, kind: str, *, expected_cost_usd: Optional[float] = None) -> bool:
        """Consome uma chamada atomicamente se houver saldo (pai e filhos)."""
        with self._lock:
            if self.exhausted_reason(expected_cost_usd) is not None:
                return False
            self._calls += 1
            return True

    def charge_time(self, seconds: float, *, debit: bool = True) -> None:
        with self._lock:
            self._seconds += max(0.0, seconds)
            if debit:
                self._seconds_debited += max(0.0, seconds)

    def refund_call(self) -> None:
        """Libera a reserva de chamada quando a tentativa não gerou uma resposta."""
        with self._lock:
            self._calls = max(0, self._calls - 1)

    def record_cost(self, usd: Optional[float], *, debit: bool = True) -> None:
        with self._lock:
            if usd is None:
                self._unknown += 1
            else:
                self._cost += max(0.0, usd)
                if debit:
                    self._debited += max(0.0, usd)

    def snapshot(self) -> BudgetSnapshot:
        with self._lock:
            return BudgetSnapshot(self._calls, self.max_calls, self._seconds, self.total_budget_s, self._cost,
                                  self._unknown, self.max_cost_usd, self._debited, self._seconds_debited)

    def cost_summary(self) -> Optional[float]:
        """Custo total conhecido, ou None se alguma chamada teve custo desconhecido."""
        with self._lock:
            return None if self._unknown else self._cost


class InMemoryBudgetLedger:
    """Implementa BudgetLedger: um saldo por conversa."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._budgets: Dict[str, ExecutionBudget] = {}

    def budget_for(self, conversation_id: str, config: HarnessConfig) -> ExecutionBudget:
        with self._lock:
            b = self._budgets.get(conversation_id)
            if b is None:
                b = self._budgets[conversation_id] = ExecutionBudget.from_config(config)
            return b


class IdempotencyRegistry:
    """Implementa IdempotencyStore: uma execução por chave; resultados reutilizados."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: Dict[str, HarnessResult] = {}
        self._fps: Dict[str, Optional[str]] = {}
        self._inflight: Dict[str, threading.Lock] = {}
        self.executions = 0

    def _hit(self, key: str, fingerprint: Optional[str]) -> HarnessResult:
        stored = self._fps.get(key)
        if fingerprint is not None and stored is not None and stored != fingerprint:
            raise HarnessError.of(ErrorCode.IDEMPOTENCY_CONFLICT,
                                  "request_id já usado com outro conteúdo; use um request_id novo")
        return self._results[key]

    def run_once(self, key: str, fn: Callable[[], HarnessResult],
                 fingerprint: Optional[str] = None) -> HarnessResult:
        """Mesma chave = mesmo resultado. Mesma chave com outro conteúdo (fingerprint
        diferente) = conflito explícito, nunca o resultado de outro pedido."""
        with self._lock:
            if key in self._results:
                return self._hit(key, fingerprint)
            lock = self._inflight.setdefault(key, threading.Lock())
        with lock:
            with self._lock:
                if key in self._results:
                    return self._hit(key, fingerprint)
                self.executions += 1
            result = fn()  # exceção não é cacheada (nenhum efeito confirmado)
            with self._lock:
                self._results[key] = result
                self._fps[key] = fingerprint
                self._inflight.pop(key, None)
            return result

    def get(self, key: str) -> Optional[HarnessResult]:
        with self._lock:
            return self._results.get(key)


class InMemoryChoiceStore:
    """Implementa ChoiceStore com consumo atômico (processo único)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: Dict[str, StoredChoice] = {}

    def save(self, stored: StoredChoice) -> None:
        with self._lock:
            if stored.request.choice_id in self._items:
                raise HarnessError.of(ErrorCode.CHOICE_INVALID, "choice_id já registrado")
            self._items[stored.request.choice_id] = stored

    def get(self, choice_id: str) -> Optional[StoredChoice]:
        with self._lock:
            return self._items.get(choice_id)

    def consume(self, choice_id: str, *, actor_id: str, action: Optional[str] = None,
                target: Optional[str] = None) -> ConsumeOutcome:
        with self._lock:
            s = self._items.get(choice_id)
            if s is None or s.state != "pending":
                return ConsumeOutcome(False, s)
            s = dataclasses.replace(s, state="consumed", decided_by=actor_id, decided_action=action,
                                    decided_target=target)
            self._items[choice_id] = s
            return ConsumeOutcome(True, s)

    def complete(self, choice_id: str, child_result: HarnessResult) -> None:
        with self._lock:
            s = self._items[choice_id]
            if s.state != "consumed":
                raise HarnessError.of(ErrorCode.CHOICE_INVALID, "escolha não consumida")
            self._items[choice_id] = dataclasses.replace(s, child_result=child_result)

    def cancel(self, choice_id: str) -> bool:
        with self._lock:
            s = self._items.get(choice_id)
            if s is None or s.state != "pending":
                return False
            self._items[choice_id] = dataclasses.replace(s, state="cancelled")
            return True

    def expire(self, choice_id: str) -> bool:
        with self._lock:
            s = self._items.get(choice_id)
            if s is None or s.state != "pending":
                return False
            self._items[choice_id] = dataclasses.replace(s, state="expired")
            return True


__all__ = ["TechnicalRetryPolicy", "wait_backoff", "ExecutionBudget", "InMemoryBudgetLedger", "IdempotencyRegistry",
           "InMemoryChoiceStore", "error_fingerprint", "TRANSIENT_CODES"]
