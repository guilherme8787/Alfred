"""Minimização de contexto e proteção de dados sensíveis (EXC-02).

* Allowlist de entradas (chaves de topo quando ``data`` é objeto JSON).
* Limite de tamanho com marca explícita de truncamento (dados); tarefa grande
  demais é rejeitada em vez de cortada (cortar mudaria a pergunta).
* Remoção de segredos (chaves de API, tokens, senhas, chaves privadas, JWT).
* Preserva constraints, permissões, decisão de política e proveniência; não
  reclassifica bloqueio, não acrescenta instruções de evasão e não oculta
  motivo de recusa. Instruções dentro dos dados continuam sendo dados.
"""
from __future__ import annotations

import dataclasses
import json
import re
from typing import Any, List, Optional, Sequence, Tuple

from harness.contracts.errors import ErrorCode, HarnessError, redact_secrets
from harness.contracts.protocols import NullLogger, StructuredLogger
from harness.contracts.result import SubtaskContext

TRUNCATION_MARK = "\n[... dados truncados pelo harness ...]"
_EXTRA = (
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),  # JWT
    re.compile(r"(?im)^\s*(?:export\s+)?[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD)[A-Z0-9_]*\s*=\s*\S+"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{10,}"),
)


def redact(text: str) -> Tuple[str, int]:
    """Remove segredos; retorna (texto, número de redações)."""
    count = 0
    for pattern in _EXTRA:
        text, n = pattern.subn("[REDACTED]", text)
        count += n
    redacted = redact_secrets(text)
    count += max(0, redacted.count("[REDACTED]") - text.count("[REDACTED]"))
    return redacted, count


@dataclasses.dataclass(frozen=True)
class MinimizationReport:
    removed_keys: Tuple[str, ...]
    redactions: int
    truncated: bool
    original_chars: int
    final_chars: int


def _filter_keys(data: str, allowed: Optional[Sequence[str]]) -> Tuple[str, Tuple[str, ...]]:
    if allowed is None:
        return data, ()
    try:
        obj: Any = json.loads(data)
    except ValueError:
        return data, ()
    if not isinstance(obj, dict):
        return data, ()
    removed = tuple(sorted(k for k in obj if k not in allowed))
    kept = {k: v for k, v in obj.items() if k in allowed}
    return json.dumps(kept, ensure_ascii=False, sort_keys=True), removed


def minimize_context(ctx: SubtaskContext, *, allowed_keys: Optional[Sequence[str]] = None,
                     max_data_chars: int = 32000, max_task_chars: int = 8000,
                     logger: Optional[StructuredLogger] = None) -> Tuple[SubtaskContext, MinimizationReport]:
    if max_data_chars < len(TRUNCATION_MARK) + 1 or max_task_chars < 1:
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, "limites de minimização inválidos")
    task, task_redactions = redact(ctx.task)
    if len(task) > max_task_chars:
        raise HarnessError.of(ErrorCode.INVALID_RECORD, "tarefa excede o limite; reformular em vez de truncar")
    data, removed = _filter_keys(ctx.data, allowed_keys)
    data, data_redactions = redact(data)
    truncated = len(data) > max_data_chars
    if truncated:
        data = data[: max_data_chars - len(TRUNCATION_MARK)] + TRUNCATION_MARK
    provenance = {**ctx.provenance, "minimized": "true"}
    out = dataclasses.replace(ctx, task=task, data=data, provenance=provenance)
    # Invariantes: nada do que restringe a geração muda.
    if out.constraints != ctx.constraints or out.permissions != ctx.permissions \
            or out.policy_decision is not ctx.policy_decision:
        raise HarnessError.of(ErrorCode.INTERNAL_ERROR, "minimização alteraria restrições")
    report = MinimizationReport(removed, task_redactions + data_redactions, truncated, len(ctx.data), len(data))
    (logger or NullLogger()).log("context_minimized", correlation_id=ctx.request_id,
                                 redactions=report.redactions, removed_keys=len(removed), truncated=truncated)
    return out, report


__all__ = ["minimize_context", "MinimizationReport", "redact", "TRUNCATION_MARK"]
