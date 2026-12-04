"""Seleção de modelo por capacidades e recursos (RTM-05).

Filtra capacidades, contexto e quantização; estima footprint como
memória do modelo + KV cache do contexto pedido + margem configurada; reserva
atomicamente no dispositivo; revalida contra a memória livre do inventário
atualizado (o chamador força refresh antes). Tamanho em disco não é usado.
Modelo sem estimativa de memória (nem do runtime, nem do operador) não é
selecionável. Após OOM, a mesma combinação modelo/dispositivo só é tentada de
novo se a memória livre aumentar.
"""
from __future__ import annotations

import contextlib
import dataclasses
import threading
from datetime import timedelta
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from harness.contracts.config import HarnessConfig, ModelRequirements, ResourcePolicy
from harness.contracts.errors import ErrorCode, HarnessError, Tier
from harness.contracts.protocols import Clock, SystemClock
from harness.contracts.result import Device, HardwareInventory, ModelDescriptor, Selection
from harness.models.reservations import ReservationManager
from harness.models.tiers import resolve_tier

DEFAULT_CONTEXT_TOKENS = 4096


def check_requirements(model: ModelDescriptor, req: ModelRequirements) -> Optional[str]:
    """None se satisfaz; senão o motivo. Desconhecido não satisfaz requisito obrigatório."""
    missing = [c for c in req.capabilities if c not in model.capabilities]
    if missing:
        return f"capacidades ausentes/desconhecidas: {', '.join(missing)}"
    if req.context_tokens is not None and (model.context_tokens is None or model.context_tokens < req.context_tokens):
        return "contexto insuficiente ou desconhecido"
    if req.quantization is not None and (model.quantization or "").lower() != req.quantization.lower():
        return "quantização diferente ou desconhecida"
    return None


def estimate_footprint(model: ModelDescriptor, req: ModelRequirements, policy: ResourcePolicy) -> Optional[int]:
    base = model.estimated_memory_mib if model.estimated_memory_mib is not None else req.estimated_memory_mib
    if base is None:
        return None
    ctx = req.context_tokens or model.context_tokens or DEFAULT_CONTEXT_TOKENS
    kv = int(round(policy.kv_cache_mib_per_1k_tokens * ctx / 1000.0))
    return base + kv + policy.memory_margin_mib


@dataclasses.dataclass(frozen=True)
class Rejection:
    model_key: str
    reason: str


class ResourceModelSelector:
    """Implementa ModelSelector."""

    def __init__(self, reservations: Optional[ReservationManager] = None, clock: Optional[Clock] = None) -> None:
        self.clock = clock or SystemClock()
        self.reservations = reservations or ReservationManager(self.clock)
        self._oom: Dict[Tuple[str, str], int] = {}
        self._lock = threading.Lock()
        self.last_rejections: List[Rejection] = []

    def _devices(self, inventory: HardwareInventory, allow_cpu: bool) -> List[Device]:
        kinds = ("gpu", "unified", "cpu") if allow_cpu else ("gpu", "unified")
        devs = [d for d in inventory.devices if d.kind in kinds and d.free_mib is not None]
        return sorted(devs, key=lambda d: (d.kind == "cpu", -(d.free_mib or 0)))

    def reserve(self, models: List[ModelDescriptor], inventory: HardwareInventory,
                config: HarnessConfig) -> Selection:
        policy, req = config.resources, config.model_requirements
        tier = resolve_tier(inventory, requested=config.tier, margin_mib=policy.memory_margin_mib,
                            allow_cpu=policy.allow_cpu)  # override insuficiente levanta capability_mismatch
        rejections: List[Rejection] = []
        compatible = []
        for m in models:
            reason = check_requirements(m, req)
            if reason:
                rejections.append(Rejection(m.key, reason))
                continue
            fp = estimate_footprint(m, req, policy)
            if fp is None:
                rejections.append(Rejection(m.key, "memória estimada desconhecida; configurar estimativa"))
                continue
            compatible.append((m, fp))
        devices = self._devices(inventory, policy.allow_cpu)
        for m, fp in compatible:
            for d in devices:
                with self._lock:
                    oom_free = self._oom.get((m.key, d.id))
                if oom_free is not None and (d.free_mib or 0) <= oom_free:
                    rejections.append(Rejection(m.key, f"OOM anterior em {d.id} sem aumento de memória livre"))
                    continue
                try:
                    res = self.reservations.reserve(d.id, fp, d.free_mib or 0, m.key)
                except HarnessError:
                    rejections.append(Rejection(m.key, f"não cabe em {d.id} ({fp} MiB)"))
                    continue
                self.last_rejections = rejections
                expires = self.clock.now() + timedelta(seconds=self.reservations.ttl_s)
                return Selection(m, d.id, tier.tier, res.reservation_id, expires, fp)
        self.last_rejections = rejections
        if not compatible:
            raise HarnessError.of(ErrorCode.SETUP_REQUIRED,
                                  "nenhum modelo compatível com requisitos e estimativa de memória")
        raise HarnessError.of(ErrorCode.RESOURCE_EXHAUSTED, "nenhum dispositivo com memória livre suficiente")

    def release(self, reservation_id: str) -> None:
        self.reservations.release(reservation_id)

    def report_oom(self, selection: Selection, inventory: HardwareInventory) -> None:
        """Registra OOM: repetir exige mais memória livre no dispositivo."""
        if selection.device_id is None:
            return
        dev = inventory.device(selection.device_id)
        with self._lock:
            self._oom[(selection.model.key, selection.device_id)] = dev.free_mib if dev and dev.free_mib else 0

    @contextlib.contextmanager
    def reservation(self, models: List[ModelDescriptor], inventory: HardwareInventory,
                    config: HarnessConfig) -> Iterator[Selection]:
        """Liberação garantida em finally, inclusive cancelamento/exceção."""
        sel = self.reserve(models, inventory, config)
        try:
            yield sel
        finally:
            self.release(sel.reservation_id)


__all__ = ["ResourceModelSelector", "check_requirements", "estimate_footprint", "Rejection",
           "DEFAULT_CONTEXT_TOKENS"]
