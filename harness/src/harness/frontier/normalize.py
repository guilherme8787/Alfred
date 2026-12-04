"""Normalização de resultados brutos de processo em FrontierResponse (FRT-04).

Regras: protocolo (JSON/JSONL) é separado do conteúdo; limites de captura e
perda de dados viram erro explícito; stderr e exit code nunca são
classificados automaticamente como política; a decisão de política recebida
é preservada sem alteração.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

from harness.contracts.errors import ErrorCode, ErrorInfo, PolicyDecision, ResultSource, sanitize_text
from harness.contracts.result import Artifact, FrontierResponse, ProcessResult, RefusalAssessment


def decode_bytes(raw: bytes) -> Tuple[str, bool]:
    """Decodifica UTF-8; retorna (texto, houve_perda)."""
    try:
        return raw.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), True


def process_result_from_raw(stdout: bytes, stderr: bytes, exit_code: Optional[int], *, started: float,
                            finished: float, timed_out: bool = False, cancelled: bool = False,
                            truncated: bool = False) -> ProcessResult:
    """Constrói ProcessResult a partir de bytes e marcas de relógio monotônico."""
    if finished < started:
        raise ValueError("relógio monotônico regrediu: finished < started")
    out, lossy_out = decode_bytes(stdout)
    err, lossy_err = decode_bytes(stderr)
    return ProcessResult(out, err, exit_code, int(round((finished - started) * 1000)), timed_out, cancelled,
                         truncated, lossy_out, lossy_err)


def parse_jsonl(text: str) -> Tuple[List[Dict[str, Any]], int, bool]:
    """Separa eventos JSONL do protocolo. Retorna (eventos, linhas_malformadas, parcial_final)."""
    events: List[Dict[str, Any]] = []
    malformed = 0
    lines = text.split("\n")
    partial = bool(lines and lines[-1].strip())
    for i, line in enumerate(lines):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            if not (partial and i == len(lines) - 1):
                malformed += 1
            continue
        if isinstance(obj, dict):
            events.append(obj)
            if partial and i == len(lines) - 1:
                partial = False  # última linha completa sem \n final
        else:
            malformed += 1
    return events, malformed, partial


def process_metadata(result: ProcessResult, provider_id: str, **extra: Any) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "provider_id": provider_id,
        "exit_code": result.exit_code,
        "duration_ms": result.duration_ms,
        "timed_out": result.timed_out,
        "cancelled": result.cancelled,
        "truncated": result.truncated,
        "stdout_chars": len(result.stdout),
        "stderr_chars": len(result.stderr),
        "stdout_lossy": result.stdout_lossy,
        "stderr_lossy": result.stderr_lossy,
        "stderr_excerpt": sanitize_text(result.stderr, 200),
    }
    meta.update(extra)
    return meta


def transport_error(result: ProcessResult) -> Optional[ErrorInfo]:
    """Erros do transporte do processo, em ordem de precedência."""
    if result.cancelled:
        return ErrorInfo.of(ErrorCode.CANCELLED, "processo cancelado")
    if result.timed_out:
        return ErrorInfo.of(ErrorCode.TIMEOUT, "processo excedeu o deadline")
    if result.truncated:
        return ErrorInfo.of(ErrorCode.OUTPUT_TRUNCATED, "saída excedeu o limite de captura; dados perdidos")
    if result.stdout_lossy:
        return ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "stdout com UTF-8 inválido; conteúdo não confiável")
    if result.exit_code is None:
        return ErrorInfo.of(ErrorCode.UNKNOWN, "processo terminou sem código de saída")
    if result.exit_code != 0:
        # Sem evidência suficiente: unknown, nunca política nem fallback automático.
        return ErrorInfo.of(ErrorCode.UNKNOWN, f"processo terminou com código {result.exit_code}")
    return None


def normalize(result: ProcessResult, *, request_id: str, provider_id: str, model: Optional[str] = None,
              content: Optional[str] = None, media_type: str = "text/plain",
              policy_decision: PolicyDecision = PolicyDecision.CLEAR, error: Optional[ErrorInfo] = None,
              refusal_assessment: Optional[RefusalAssessment] = None, cost_usd: Optional[float] = None,
              extra_metadata: Optional[Mapping[str, Any]] = None) -> FrontierResponse:
    """Converte ProcessResult em FrontierResponse.

    ``content`` é o texto já extraído do protocolo pelo adapter; quando None,
    stdout inteiro é tratado como conteúdo. ``error`` permite ao adapter
    informar classificação técnica estruturada (ex.: autenticação).
    """
    meta = process_metadata(result, provider_id, **dict(extra_metadata or {}))
    policy = PolicyDecision(policy_decision)
    err = transport_error(result)
    if err is None and error is not None:
        err = error
    if err is None:
        text = result.stdout if content is None else content
        if not text.strip():
            err = ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "saída vazia")
        else:
            artifact = Artifact(text, media_type, ResultSource.FRONTIER_CLI, model, request_id)
            return FrontierResponse(artifact, None, policy, refusal_assessment, meta, cost_usd=cost_usd)
    return FrontierResponse(None, err, policy, refusal_assessment, meta, cost_usd=cost_usd)


__all__ = ["decode_bytes", "process_result_from_raw", "parse_jsonl", "process_metadata", "transport_error",
           "normalize"]
