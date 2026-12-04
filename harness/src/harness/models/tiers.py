"""Resolução indicativa de tiers de hardware (HWD-04).

Tiers são pistas, não garantia de que um modelo cabe: a seleção final
(RTM-05) usa footprint, contexto, quantização, margem e reservas. Limiares
históricos sobre memória utilizável de UM dispositivo (livre - margem):
<12000 MiB tier1; >=12000 tier2; >=20000 tier3; tier4 apenas para memória
unificada confirmada com >=64000 MiB. Duas GPUs pequenas nunca viram uma grande.
"""
from __future__ import annotations

import dataclasses
from typing import Optional, Tuple

from harness.contracts.errors import TIER_ORDER, ErrorCode, HarnessError, Tier
from harness.contracts.result import Device, HardwareInventory

TIER2_MIN_MIB = 12000
TIER3_MIN_MIB = 20000
TIER4_UNIFIED_MIN_MIB = 64000


@dataclasses.dataclass(frozen=True)
class TierResolution:
    tier: Tier
    device_id: Optional[str]
    usable_mib: Optional[int]
    basis: str  # gpu | unified | cpu | none
    warnings: Tuple[str, ...] = ()
    indicative: bool = True


def tier_for(usable_mib: int, kind: str) -> Tier:
    if kind == "unified" and usable_mib >= TIER4_UNIFIED_MIN_MIB:
        return Tier.TIER_4_UNIFIED_128GB
    if usable_mib >= TIER3_MIN_MIB:
        return Tier.TIER_3_24GB_PLUS
    if usable_mib >= TIER2_MIN_MIB:
        return Tier.TIER_2_16GB
    return Tier.TIER_1_8GB


def _usable(device: Device, margin_mib: int) -> Optional[int]:
    if device.free_mib is None:
        return None
    return max(0, device.free_mib - margin_mib)


def resolve_tier(inventory: HardwareInventory, *, requested: Tier = Tier.AUTO, margin_mib: int = 0,
                 allow_cpu: bool = True) -> TierResolution:
    if margin_mib < 0:
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, "margem negativa")
    warnings = []
    best: Optional[Tuple[int, int, Device]] = None
    for d in inventory.devices:
        if d.kind not in ("gpu", "unified"):
            continue
        usable = _usable(d, margin_mib)
        if usable is None:
            warnings.append(f"{d.id}: memória livre desconhecida; ignorado na resolução")
            continue
        rank = TIER_ORDER.index(tier_for(usable, d.kind))
        if best is None or (rank, usable) > (best[0], best[1]):
            best = (rank, usable, d)
    if best is not None:
        rank, usable, dev = best
        resolution = TierResolution(TIER_ORDER[rank], dev.id, usable, dev.kind, tuple(warnings))
    else:
        cpu = next((d for d in inventory.devices if d.kind == "cpu" and d.free_mib is not None), None)
        if allow_cpu and cpu is not None:
            warnings.append("fallback CPU: tier_1 indicativo; não garante viabilidade do modelo")
            resolution = TierResolution(Tier.TIER_1_8GB, cpu.id, _usable(cpu, margin_mib), "cpu", tuple(warnings))
        else:
            warnings.append("sem memória mensurável; tier_1 apenas nominal, viabilidade desconhecida")
            resolution = TierResolution(Tier.TIER_1_8GB, None, None, "none", tuple(warnings))
    if requested is Tier.AUTO:
        return resolution
    requested = Tier(requested)
    if TIER_ORDER.index(requested) > TIER_ORDER.index(resolution.tier):
        raise HarnessError.of(ErrorCode.CAPABILITY_MISMATCH,
                              f"override {requested.value} insuficiente: hardware resolve {resolution.tier.value}")
    return dataclasses.replace(resolution, tier=requested,
                               warnings=resolution.warnings + (f"override manual para {requested.value}",))


__all__ = ["TierResolution", "tier_for", "resolve_tier", "TIER2_MIN_MIB", "TIER3_MIN_MIB", "TIER4_UNIFIED_MIN_MIB"]
