"""Diagnóstico de provisionamento (RTM-06).

Produz achados estruturados e sugestões informativas quando falta runtime ou
modelo compatível. Nunca instala, baixa, inicia serviço ou executa comando:
este módulo não tem acesso a processos nem rede. Textos são sanitizados.
"""
from __future__ import annotations

import dataclasses
from typing import List, Optional, Sequence, Tuple

from harness.contracts.config import ModelRequirements
from harness.contracts.errors import ErrorCode, ErrorInfo, sanitize_text
from harness.contracts.result import ModelDescriptor
from harness.runtimes.registry import RegistrySnapshot


@dataclasses.dataclass(frozen=True)
class Finding:
    code: str
    detail: str


@dataclasses.dataclass(frozen=True)
class ProvisioningDiagnosis:
    findings: Tuple[Finding, ...]
    suggestions: Tuple[str, ...]

    @property
    def setup_required(self) -> bool:
        return bool(self.findings)


def _requirement_text(req: ModelRequirements) -> str:
    parts = []
    if req.capabilities:
        parts.append("capacidades " + ", ".join(req.capabilities))
    if req.context_tokens:
        parts.append(f"contexto >= {req.context_tokens} tokens")
    if req.quantization:
        parts.append(f"quantização {req.quantization}")
    return "; ".join(parts) or "sem requisitos específicos"


def _incompatible(model: ModelDescriptor, req: ModelRequirements) -> Optional[str]:
    missing = [c for c in req.capabilities if c not in model.capabilities]
    if missing:
        return "capacidades ausentes ou desconhecidas: " + ", ".join(missing)
    if req.context_tokens and (model.context_tokens or 0) < req.context_tokens:
        return "contexto insuficiente ou desconhecido"
    if req.quantization and (model.quantization or "").lower() != req.quantization.lower():
        return "quantização diferente ou desconhecida"
    if model.estimated_memory_mib is None and req.estimated_memory_mib is None:
        return "memória estimada desconhecida"
    return None


def diagnose(snapshot: Optional[RegistrySnapshot], requirements: ModelRequirements,
             models: Optional[Sequence[ModelDescriptor]] = None,
             errors: Sequence[ErrorInfo] = ()) -> ProvisioningDiagnosis:
    findings: List[Finding] = []
    suggestions: List[str] = []
    models = list(models if models is not None else (snapshot.models if snapshot else ()))
    endpoints = snapshot.endpoints if snapshot else ()
    if snapshot is not None and not endpoints:
        findings.append(Finding("no_runtime_configured", "nenhum runtime_endpoint configurado"))
        suggestions.append("Instale e inicie manualmente um runtime local (Ollama, LM Studio ou vLLM) e registre "
                           "seu endereço loopback em runtime_endpoints.")
    for e in endpoints:
        if not e.available:
            code = e.error.code.value if e.error else "unavailable"
            findings.append(Finding("runtime_unavailable", f"{e.runtime_id}/{e.endpoint_id}: {code}"))
            suggestions.append(f"Verifique se o runtime {e.runtime_id} ({e.endpoint_id}) está em execução e "
                               "acessível no endereço local configurado.")
        elif e.model_count == 0:
            findings.append(Finding("runtime_without_models", f"{e.runtime_id}/{e.endpoint_id}: sem modelos"))
            hint = "por exemplo `ollama pull <modelo>`" if e.runtime_id == "ollama" else \
                "pela interface/CLI do próprio runtime"
            suggestions.append(f"Disponibilize manualmente um modelo em {e.runtime_id} ({hint}); o harness não "
                               "baixa nem instala modelos automaticamente.")
    if models:
        reasons = {m.key: _incompatible(m, requirements) for m in models}
        bad = {k: r for k, r in reasons.items() if r}
        if len(bad) == len(models):
            findings.append(Finding("no_compatible_model", f"{len(models)} modelo(s) sem compatibilidade"))
            for key, reason in list(bad.items())[:10]:
                findings.append(Finding("incompatible_model", f"{key}: {reason}"))
            suggestions.append("Forneça um modelo local que atenda: " + _requirement_text(requirements) + ".")
            if any("memória estimada" in r for r in bad.values()):
                suggestions.append("Declare estimated_memory_mib para o modelo (override do operador) para permitir "
                                   "verificar se cabe na memória disponível.")
    for err in errors:
        if err.code is ErrorCode.RESOURCE_EXHAUSTED:
            suggestions.append("Libere memória do dispositivo ou escolha modelo/quantização menor.")
        elif err.code is ErrorCode.AUTH_FAILED:
            suggestions.append("Verifique manualmente a autenticação do CLI/runtime; nenhuma credencial é alterada "
                               "pelo harness.")
    unique = []
    for s in suggestions:
        s = sanitize_text(s, 400)
        if s not in unique:
            unique.append(s)
    findings_s = tuple(Finding(f.code, sanitize_text(f.detail, 300)) for f in findings)
    return ProvisioningDiagnosis(findings_s, tuple(unique))


class ProvisioningAdvisorImpl:
    """Implementa ProvisioningAdvisor a partir do último snapshot do registry."""

    def __init__(self, registry: object = None) -> None:
        self.registry = registry

    def suggestions(self, models: Sequence[ModelDescriptor], requirements: ModelRequirements,
                    errors: Sequence[ErrorInfo]) -> List[str]:
        snapshot = getattr(self.registry, "last_snapshot", None)
        return list(diagnose(snapshot, requirements, models, errors).suggestions)


__all__ = ["Finding", "ProvisioningDiagnosis", "diagnose", "ProvisioningAdvisorImpl"]
