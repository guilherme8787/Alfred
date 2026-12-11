"""Persistência em arquivos para a bridge (ORC-05).

Cada invocação da bridge é um processo novo; escolhas pendentes,
resultados idempotentes e budget da conversa precisam sobreviver entre
processos. Decisões atômicas usam criação exclusiva de arquivo (O_EXCL) e
gravações usam arquivo temporário + rename. Nenhum segredo é persistido.
"""
from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from harness.contracts.config import HarnessConfig
from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import BudgetSnapshot, ConsumeOutcome, StoredChoice
from harness.contracts.result import HarnessResult, SubtaskContext, UserChoiceRequest
from harness.orchestration.retry import ExecutionBudget


def _key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:40]


def _atomic_write(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)  # pasta preexistente com permissão larga também é corrigida
    return path


class FileChoiceStore:
    """ChoiceStore persistente; o marcador ``.decided`` torna consume/cancel/expire atômicos."""

    def __init__(self, root: Path) -> None:
        self.dir = _private_dir(Path(root) / "choices")

    def _paths(self, choice_id: str):
        k = _key(choice_id)
        return self.dir / f"{k}.json", self.dir / f"{k}.decided", self.dir / f"{k}.result.json"

    def save(self, stored: StoredChoice) -> None:
        data, _, _ = self._paths(stored.request.choice_id)
        payload = {"request": stored.request.to_dict(), "context": stored.context.to_dict(),
                   "config": stored.config.to_dict()}
        try:
            fd = os.open(data, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise HarnessError.of(ErrorCode.CHOICE_INVALID, "choice_id já registrado") from None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, sort_keys=True)

    def get(self, choice_id: str) -> Optional[StoredChoice]:
        data, decided, result = self._paths(choice_id)
        if not data.exists():
            return None
        payload = json.loads(data.read_text(encoding="utf-8"))
        state, actor, action, target = "pending", None, None, None
        if decided.exists():
            marker = json.loads(decided.read_text(encoding="utf-8") or "{}")
            state, actor = marker.get("state", "consumed"), marker.get("actor_id")
            action, target = marker.get("action"), marker.get("target")
        child = HarnessResult.from_dict(json.loads(result.read_text(encoding="utf-8"))) if result.exists() else None
        return StoredChoice(UserChoiceRequest.from_dict(payload["request"]),
                            SubtaskContext.from_dict(payload["context"]),
                            HarnessConfig.from_dict(payload["config"]), state, actor, child, action, target)

    def choice_ids(self) -> list:
        """Ids de todas as decisões registradas (para listagem)."""
        ids = []
        for path in self.dir.glob("*.json"):
            if path.name.endswith(".result.json"):
                continue
            try:
                ids.append(json.loads(path.read_text(encoding="utf-8"))["request"]["choice_id"])
            except (OSError, ValueError, KeyError):
                continue
        return ids

    def _decide(self, choice_id: str, state: str, actor_id: Optional[str], action: Optional[str] = None,
                target: Optional[str] = None) -> bool:
        data, decided, _ = self._paths(choice_id)
        if not data.exists():
            return False
        try:
            fd = os.open(decided, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"state": state, "actor_id": actor_id, "action": action, "target": target,
                       "at": time.time()}, fh)
        return True

    def consume(self, choice_id: str, *, actor_id: str, action: Optional[str] = None,
                target: Optional[str] = None) -> ConsumeOutcome:
        won = self._decide(choice_id, "consumed", actor_id, action, target)
        return ConsumeOutcome(won, self.get(choice_id))

    def complete(self, choice_id: str, child_result: HarnessResult) -> None:
        _, decided, result = self._paths(choice_id)
        if not decided.exists():
            raise HarnessError.of(ErrorCode.CHOICE_INVALID, "escolha não consumida")
        _atomic_write(result, child_result.to_dict())

    def cancel(self, choice_id: str) -> bool:
        return self._decide(choice_id, "cancelled", None)

    def expire(self, choice_id: str) -> bool:
        return self._decide(choice_id, "expired", None)


class FileIdempotencyStore:
    """IdempotencyStore entre processos: um resultado por chave; exceções não são gravadas."""

    def __init__(self, root: Path, *, wait_s: float = 360.0, poll_s: float = 0.05) -> None:
        self.dir = _private_dir(Path(root) / "results")
        self.wait_s, self.poll_s = wait_s, poll_s
        self._lock = threading.Lock()
        self.executions = 0

    @staticmethod
    def _load(path: Path):
        """(fingerprint, resultado). Arquivo antigo (só o resultado) = fingerprint desconhecida."""
        doc = json.loads(path.read_text(encoding="utf-8"))
        if "result" in doc and "schema_version" not in doc:
            return doc.get("fingerprint"), HarnessResult.from_dict(doc["result"])
        return None, HarnessResult.from_dict(doc)

    def _hit(self, path: Path, fingerprint: Optional[str]) -> HarnessResult:
        stored, res = self._load(path)
        if fingerprint is not None and stored is not None and stored != fingerprint:
            raise HarnessError.of(ErrorCode.IDEMPOTENCY_CONFLICT,
                                  "request_id já usado com outro conteúdo; use um request_id novo")
        return res

    def get(self, key: str) -> Optional[HarnessResult]:
        path = self.dir / f"{_key(key)}.json"
        return self._load(path)[1] if path.exists() else None

    def run_once(self, key: str, fn: Callable[[], HarnessResult],
                 fingerprint: Optional[str] = None) -> HarnessResult:
        k = _key(key)
        result, lock = self.dir / f"{k}.json", self.dir / f"{k}.lock"
        deadline = time.monotonic() + self.wait_s
        while True:
            if result.exists():
                return self._hit(result, fingerprint)
            try:
                fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                break
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise HarnessError.of(ErrorCode.UNAVAILABLE, "mesma solicitação em execução por outro processo")
                time.sleep(self.poll_s)
        try:
            if result.exists():
                return self._hit(result, fingerprint)
            with self._lock:
                self.executions += 1
            out = fn()
            _atomic_write(result, {"fingerprint": fingerprint, "result": out.to_dict()})
            return out
        finally:
            try:
                lock.unlink()
            except FileNotFoundError:
                pass


class _PersistentBudget(ExecutionBudget):
    """Budget cujo saldo é relido/gravado sob flock a cada mutação (pai e filhos)."""

    def __init__(self, path: Path, config: HarnessConfig) -> None:
        super().__init__(total_budget_s=config.total_budget_s, max_calls=config.max_calls,
                         max_cost_usd=config.max_cost_usd)
        self.path, self.lockpath = path, path.with_suffix(".lock")
        with self._file_lock():
            self._load()

    def _file_lock(self):
        class _L:
            def __init__(s, p):  # noqa: N805
                s.p = p

            def __enter__(s):  # noqa: N805
                s.fh = open(s.p, "a")
                fcntl.flock(s.fh, fcntl.LOCK_EX)

            def __exit__(s, *a):  # noqa: N805
                fcntl.flock(s.fh, fcntl.LOCK_UN)
                s.fh.close()
        return _L(self.lockpath)

    def _load(self) -> None:
        if self.path.exists():
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            snap = BudgetSnapshot(**{k: v for k, v in doc.items() if k in BudgetSnapshot.__dataclass_fields__})
            self._calls, self._seconds = snap.calls_used, snap.seconds_used
            self._seconds_debited = snap.seconds_used if snap.seconds_debited is None else snap.seconds_debited
            self._cost, self._unknown = snap.cost_usd_known, snap.unknown_cost_calls
            self._debited = snap.cost_usd_known if snap.cost_usd_debited is None else snap.cost_usd_debited

    def _save(self) -> None:
        _atomic_write(self.path, {**dataclasses.asdict(ExecutionBudget.snapshot(self)),
                                  "conversa": getattr(self, "conversa", None)})

    def snapshot(self) -> BudgetSnapshot:
        with self._file_lock():
            self._load()
        return ExecutionBudget.snapshot(self)

    def _mutate(self, fn: Callable[[], Any]) -> Any:
        with self._file_lock():
            self._load()
            out = fn()
            self._save()
            return out

    def try_start_call(self, kind: str, *, expected_cost_usd: Optional[float] = None) -> bool:
        return self._mutate(lambda: ExecutionBudget.try_start_call(self, kind, expected_cost_usd=expected_cost_usd))

    def charge_time(self, seconds: float, *, debit: bool = True) -> None:
        self._mutate(lambda: ExecutionBudget.charge_time(self, seconds, debit=debit))

    def refund_call(self) -> None:
        self._mutate(lambda: ExecutionBudget.refund_call(self))

    def record_cost(self, usd: Optional[float], *, debit: bool = True) -> None:
        self._mutate(lambda: ExecutionBudget.record_cost(self, usd, debit=debit))

    def remaining_s(self) -> float:
        with self._file_lock():
            self._load()
        return ExecutionBudget.remaining_s(self)


class FileBudgetLedger:
    def __init__(self, root: Path) -> None:
        self.dir = _private_dir(Path(root) / "budgets")

    def budget_for(self, conversation_id: str, config: HarnessConfig) -> ExecutionBudget:
        b = _PersistentBudget(self.dir / f"{_key(conversation_id)}.json", config)
        b.conversa = conversation_id
        return b

    def conversations(self) -> list:
        """(conversa, snapshot) de todo saldo gravado, para a tela listar."""
        out = []
        for path in self.dir.glob("*.json"):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if doc.get("conversa"):
                out.append((doc["conversa"], BudgetSnapshot(**{k: v for k, v in doc.items()
                                                               if k in BudgetSnapshot.__dataclass_fields__})))
        return out


__all__ = ["FileChoiceStore", "FileIdempotencyStore", "FileBudgetLedger"]
