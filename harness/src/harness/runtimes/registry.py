"""Registro unificado de modelos (RTM-04).

Agrega por (runtime, endpoint, model): o mesmo nome em runtimes diferentes
não colide. Indisponibilidade parcial é registrada por endpoint sem eliminar
os demais. Capacidades/estimativas declaradas pelo operador enriquecem os
descritores; o que não é conhecido permanece desconhecido. Discovery só lê
listas de modelos: nunca baixa, instala ou carrega pesos.
"""
from __future__ import annotations

import dataclasses
import threading
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from harness.contracts.errors import ErrorCode, ErrorInfo, HarnessError
from harness.contracts.protocols import RuntimeAdapter
from harness.contracts.result import ModelDescriptor


@dataclasses.dataclass(frozen=True)
class ModelOverride:
    """Metadados declarados pelo operador para um ID composto."""

    capabilities: Tuple[str, ...] = ()
    context_tokens: Optional[int] = None
    quantization: Optional[str] = None
    estimated_memory_mib: Optional[int] = None


@dataclasses.dataclass(frozen=True)
class EndpointStatus:
    runtime_id: str
    endpoint_id: str
    available: bool
    model_count: int
    error: Optional[ErrorInfo] = None


@dataclasses.dataclass(frozen=True)
class RegistrySnapshot:
    models: Tuple[ModelDescriptor, ...]
    endpoints: Tuple[EndpointStatus, ...]
    diagnostics: Tuple[str, ...]

    @property
    def empty(self) -> bool:
        return not self.models

    @property
    def unavailable(self) -> Tuple[EndpointStatus, ...]:
        return tuple(e for e in self.endpoints if not e.available)


def _adapter_key(adapter: RuntimeAdapter) -> Tuple[str, str]:
    runtime_id = getattr(adapter, "runtime_id", None)
    endpoint = getattr(adapter, "endpoint", None)
    endpoint_id = getattr(endpoint, "endpoint_id", None) or getattr(adapter, "endpoint_id", None)
    if not runtime_id or not endpoint_id:
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, "adapter sem runtime_id/endpoint_id")
    return runtime_id, endpoint_id


def apply_override(model: ModelDescriptor, override: Optional[ModelOverride]) -> ModelDescriptor:
    if override is None:
        return model
    caps = tuple(sorted(set(model.capabilities) | set(override.capabilities)))
    return dataclasses.replace(
        model, capabilities=caps,
        context_tokens=override.context_tokens if override.context_tokens is not None else model.context_tokens,
        quantization=override.quantization if override.quantization is not None else model.quantization,
        estimated_memory_mib=override.estimated_memory_mib if override.estimated_memory_mib is not None
        else model.estimated_memory_mib)


class UnifiedModelRegistry:
    """Implementa ModelRegistry sobre adapters injetados."""

    def __init__(self, adapters: Sequence[RuntimeAdapter], overrides: Optional[Mapping[str, ModelOverride]] = None,
                 exclude: Optional[Callable[[ModelDescriptor], bool]] = None) -> None:
        self.exclude = exclude
        self._adapters: Dict[Tuple[str, str], RuntimeAdapter] = {}
        for adapter in adapters:
            key = _adapter_key(adapter)
            if key in self._adapters:
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"endpoint duplicado: {key[0]}/{key[1]}")
            self._adapters[key] = adapter
        self.overrides = dict(overrides or {})
        self._lock = threading.Lock()
        self.last_snapshot: Optional[RegistrySnapshot] = None

    def discover(self, *, deadline: float) -> RegistrySnapshot:
        models: List[ModelDescriptor] = []
        statuses: List[EndpointStatus] = []
        diagnostics: List[str] = []
        seen = set()
        for (runtime_id, endpoint_id), adapter in self._adapters.items():
            try:
                listed = adapter.list_models(deadline=deadline)
            except HarnessError as exc:
                statuses.append(EndpointStatus(runtime_id, endpoint_id, False, 0, exc.info))
                diagnostics.append(f"{runtime_id}/{endpoint_id}: indisponível ({exc.info.code.value})")
                continue
            except Exception as exc:  # adapter defeituoso não derruba os demais
                info = ErrorInfo.of(ErrorCode.UNAVAILABLE, f"falha {type(exc).__name__}")
                statuses.append(EndpointStatus(runtime_id, endpoint_id, False, 0, info))
                diagnostics.append(f"{runtime_id}/{endpoint_id}: indisponível ({type(exc).__name__})")
                continue
            count = 0
            for m in listed:
                if (m.runtime_id, m.endpoint_id) != (runtime_id, endpoint_id):
                    diagnostics.append(f"{runtime_id}/{endpoint_id}: descritor de outro endpoint ignorado")
                    continue
                if m.key in seen:
                    continue
                if self.exclude is not None and self.exclude(m):
                    diagnostics.append(f"{m.key}: excluído (envio externo; não serve como fallback local)")
                    continue
                seen.add(m.key)
                enriched = apply_override(m, self.overrides.get(m.key))
                if enriched.estimated_memory_mib is None:
                    diagnostics.append(f"{m.key}: memória estimada desconhecida (configurar override)")
                models.append(enriched)
                count += 1
            statuses.append(EndpointStatus(runtime_id, endpoint_id, True, count))
        if not self._adapters:
            diagnostics.append("registry vazio: nenhum runtime_endpoint configurado")
        elif not models:
            diagnostics.append("registry vazio: nenhum modelo disponível nos runtimes configurados")
        snap = RegistrySnapshot(tuple(models), tuple(statuses), tuple(diagnostics))
        with self._lock:
            self.last_snapshot = snap
        return snap

    def list_models(self, *, deadline: float) -> List[ModelDescriptor]:
        return list(self.discover(deadline=deadline).models)

    def adapters(self) -> Dict[Tuple[str, str], RuntimeAdapter]:
        """Os adapters registrados, por (runtime, endpoint). Só leitura."""
        return dict(self._adapters)

    def runtime_for(self, model: ModelDescriptor) -> RuntimeAdapter:
        adapter = self._adapters.get((model.runtime_id, model.endpoint_id))
        if adapter is None:
            raise HarnessError.of(ErrorCode.MODEL_NOT_FOUND, f"runtime não registrado para {model.key}")
        return adapter


__all__ = ["UnifiedModelRegistry", "RegistrySnapshot", "EndpointStatus", "ModelOverride", "apply_override"]
