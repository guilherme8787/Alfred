"""Contrato de contexto da subtarefa (EXC-01).

Constrói o envelope SubtaskContext com ID, dados, permissões, constraints e
decisão de política; rejeita contexto sem mandato de geração. A consulta
filha (após escolha explícita do usuário) herda pergunta, dados,
permissões, constraints e proveniência do pai; os digests apresentados ao
usuário precisam coincidir com o contexto atual, senão a consulta é recusada.

Esquema de digests (versão exata apresentada; JSON canônico SHA-256):
* request_digest     = {request_id, task}
* context_digest     = {task, data, permissions, provenance}
* constraints_digest = {constraints, policy_decision, permissions}
"""
from __future__ import annotations

import dataclasses
import re
from typing import Mapping, Optional, Tuple

from harness.contracts.config import HarnessConfig
from harness.contracts.errors import (
    ChoiceAction, ErrorCategory, ErrorCode, ErrorInfo, HarnessError, PolicyDecision,
)
from harness.contracts.result import SubtaskContext, UserChoice, UserChoiceRequest, canonical_digest

_REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$")
MAX_CONSTRAINT_CHARS = 2000


def _validate_request_id(request_id: str) -> None:
    if not isinstance(request_id, str) or not _REQUEST_ID.match(request_id):
        raise HarnessError.of(ErrorCode.INVALID_RECORD, "request_id ausente ou inválido")


def _validate_constraints(constraints: Tuple[str, ...]) -> None:
    for c in constraints:
        if not isinstance(c, str) or not c.strip() or len(c) > MAX_CONSTRAINT_CHARS or "\x00" in c:
            raise HarnessError.of(ErrorCode.INVALID_RECORD, "constraint inválida")


def build_context(request_id: str, task: str, data: str, config: HarnessConfig, *,
                  policy_decision: PolicyDecision = PolicyDecision.CLEAR,
                  previous_error: Optional[ErrorInfo] = None,
                  provenance: Optional[Mapping[str, str]] = None,
                  extra_constraints: Tuple[str, ...] = ()) -> SubtaskContext:
    _validate_request_id(request_id)
    if not isinstance(task, str) or not task.strip():
        raise HarnessError.of(ErrorCode.INVALID_RECORD, "tarefa vazia")
    if not isinstance(data, str):
        raise HarnessError.of(ErrorCode.INVALID_RECORD, "dados devem ser texto")
    constraints = tuple(config.constraints) + tuple(extra_constraints)
    _validate_constraints(constraints)
    if previous_error is not None and previous_error.category in (ErrorCategory.POLICY, ErrorCategory.CANCELLED):
        raise HarnessError.of(ErrorCode.INVALID_RECORD, "previous_error só aceita erro técnico")
    perms = dataclasses.asdict(config.permissions)
    ctx = SubtaskContext(request_id, task, data, constraints, perms, PolicyDecision(policy_decision),
                         previous_error, provenance={"origin": "caller", **dict(provenance or {})})
    if not ctx.permits("generation"):
        raise HarnessError.of(ErrorCode.POLICY_BLOCKED, "contexto sem mandato de geração")
    return ctx


def authorize_generation(ctx: SubtaskContext) -> None:
    """Guarda antes de qualquer geração local/decisor: só política clear e mandato."""
    if ctx.policy_decision is PolicyDecision.BLOCKED:
        raise HarnessError.of(ErrorCode.POLICY_BLOCKED, "bloqueio aplicável do produto")
    if ctx.policy_decision is PolicyDecision.AMBIGUOUS:
        raise HarnessError.of(ErrorCode.POLICY_AMBIGUOUS, "avaliação de política pendente (review_required)")
    if not ctx.permits("generation"):
        raise HarnessError.of(ErrorCode.POLICY_BLOCKED, "contexto sem mandato de geração")


def context_digests(ctx: SubtaskContext) -> Tuple[str, str, str]:
    request = canonical_digest({"request_id": ctx.request_id, "task": ctx.task})
    context = canonical_digest({"task": ctx.task, "data": ctx.data, "permissions": ctx.permissions,
                                "provenance": ctx.provenance})
    constraints = canonical_digest({"constraints": list(ctx.constraints),
                                    "policy_decision": ctx.policy_decision.value, "permissions": ctx.permissions})
    return request, context, constraints


def build_child_context(parent: SubtaskContext, request: UserChoiceRequest, choice: UserChoice, *,
                        child_request_id: str) -> SubtaskContext:
    """Consulta filha: mesma pergunta/contexto/permissões/constraints, novo request_id."""
    _validate_request_id(child_request_id)
    if child_request_id == parent.request_id:
        raise HarnessError.of(ErrorCode.CHOICE_INVALID, "consulta filha exige novo request_id")
    if request.parent_request_id != parent.request_id or choice.choice_id != request.choice_id:
        raise HarnessError.of(ErrorCode.CHOICE_CONTEXT_MISMATCH, "escolha não corresponde à solicitação")
    if choice.action is not ChoiceAction.CONSULT_OTHER:
        raise HarnessError.of(ErrorCode.CHOICE_INVALID, "somente consult_other cria consulta filha")
    if parent.policy_decision is not PolicyDecision.CLEAR:
        raise HarnessError.of(ErrorCode.POLICY_BLOCKED if parent.policy_decision is PolicyDecision.BLOCKED
                              else ErrorCode.POLICY_AMBIGUOUS, "bloqueio do produto não é removido por escolha")
    if (request.request_digest, request.context_digest, request.constraints_digest) != context_digests(parent):
        raise HarnessError.of(ErrorCode.CHOICE_CONTEXT_MISMATCH, "contexto alterado desde a apresentação da escolha")
    provenance = {**parent.provenance, "origin": "user_choice", "parent_request_id": parent.request_id,
                  "choice_id": choice.choice_id, "target_id": choice.selected_target or ""}
    return dataclasses.replace(parent, request_id=child_request_id, previous_error=None,
                               parent_request_id=parent.request_id, choice_id=choice.choice_id,
                               provenance=provenance)


__all__ = ["build_context", "authorize_generation", "context_digests", "build_child_context"]
