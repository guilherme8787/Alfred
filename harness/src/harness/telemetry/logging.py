"""Logs estruturados JSON com correlation_id (QLT-01).

Uma linha JSON por evento, somente campos de uma allowlist; prompt, saída,
pergunta, tokens, argumentos e credenciais nunca são gravados (campos fora da
allowlist são descartados e contados). Valores textuais são sanitizados.
``kind`` distingue detector (classificação) de geração, escolha etc.
Exceções são registradas por tipo e mensagem sanitizada, sem stack trace.
"""
from __future__ import annotations

import contextlib
import json
import sys
import threading
from typing import Any, Iterator, Optional, TextIO

from harness.contracts.errors import format_utc, sanitize_text
from harness.contracts.protocols import Clock, SystemClock

ALLOWED_FIELDS = frozenset({
    "status", "source", "attempts", "frontier_attempts", "local_attempts", "decision_attempts", "duration_ms",
    "valid", "kind", "provider_id", "signal", "evidence_code", "choice_id", "parent_request_id", "target_id",
    "action", "targets", "error_code", "error_type", "retry", "delay_s", "runtime", "model", "endpoint_id", "path",
    "redactions", "removed_keys", "truncated", "validated", "level", "invoked", "cli", "validator_mode",
    "reservation_id", "phase", "tier", "count", "local_attempts", "conversation_id", "detector_version",
    "external_send", "cost_known", "message",
})
KINDS = frozenset({"request", "detector", "generation", "choice", "validation", "runtime", "hardware", "phase"})
_MAX_VALUE = 200


def _clean(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return sanitize_text(value, _MAX_VALUE)
    if hasattr(value, "value") and isinstance(getattr(value, "value"), str):  # enums
        return sanitize_text(value.value, _MAX_VALUE)
    return f"<{type(value).__name__}>"


class JsonLogger:
    """Implementa StructuredLogger; escreve em stderr por padrão (stdout fica para a bridge)."""

    def __init__(self, stream: Optional[TextIO] = None, clock: Optional[Clock] = None) -> None:
        self.stream = stream if stream is not None else sys.stderr
        self.clock = clock or SystemClock()
        self._lock = threading.Lock()

    def log(self, event: str, *, correlation_id: str, **fields: Any) -> None:
        record = {"ts": format_utc(self.clock.now()), "event": sanitize_text(event, 64),
                  "correlation_id": sanitize_text(correlation_id, 128)}
        dropped = 0
        for key, value in fields.items():
            if key not in ALLOWED_FIELDS:
                dropped += 1
                continue
            if key == "kind" and value not in KINDS:
                value = "other"
            record[key] = _clean(value)
        if dropped:
            record["dropped_fields"] = dropped
        line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        with self._lock:
            self.stream.write(line + "\n")
            try:
                self.stream.flush()
            except Exception:
                pass

    def log_exception(self, event: str, exc: BaseException, *, correlation_id: str, **fields: Any) -> None:
        info = getattr(exc, "info", None)
        message = getattr(info, "message_sanitized", None) or str(exc)
        self.log(event, correlation_id=correlation_id, error_type=type(exc).__name__,
                 error_code=getattr(getattr(info, "code", None), "value", None), message=message, **fields)

    @contextlib.contextmanager
    def phase(self, name: str, *, correlation_id: str) -> Iterator[None]:
        start = self.clock.monotonic()
        try:
            yield
        finally:
            self.log("phase", correlation_id=correlation_id, kind="phase", phase=name,
                     duration_ms=int(max(0.0, self.clock.monotonic() - start) * 1000))


__all__ = ["JsonLogger", "ALLOWED_FIELDS", "KINDS"]
