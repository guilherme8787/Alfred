"""Composição dos providers de hardware em um inventário único (HWD-04).

Dispositivos são mantidos individualmente (sem somar GPUs). Quando há
memória unificada confirmada, a RAM do host é o mesmo pool: o dispositivo de
CPU perde os valores de memória e ram_available_mib fica null, para que nada
seja contado duas vezes.
"""
from __future__ import annotations

import dataclasses
from typing import List, Optional, Sequence

from harness.contracts.protocols import Clock, HardwareProvider, SystemClock
from harness.contracts.result import Device, HardwareInventory


class CompositeHardwareProvider:
    def __init__(self, providers: Sequence[HardwareProvider], clock: Optional[Clock] = None) -> None:
        self.providers = list(providers)
        self.clock = clock or SystemClock()

    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory:
        devices: List[Device] = []
        warnings: List[str] = []
        cpu_count = ram = unified = None
        seen = set()
        for provider in self.providers:
            try:
                inv = provider.inventory(refresh=refresh, deadline=deadline)
            except Exception as exc:  # provider defeituoso => inventário parcial
                warnings.append(f"{type(provider).__name__}: falha {type(exc).__name__}; dados ausentes")
                continue
            warnings.extend(inv.warnings)
            for d in inv.devices:
                if d.id in seen:
                    warnings.append(f"dispositivo duplicado ignorado: {d.id}")
                    continue
                seen.add(d.id)
                devices.append(d)
            cpu_count = cpu_count if cpu_count is not None else inv.cpu_count
            ram = ram if ram is not None else inv.ram_available_mib
            unified = unified if unified is not None else inv.unified_available_mib
        if any(d.kind == "unified" for d in devices):
            devices = [dataclasses.replace(d, free_mib=None, total_mib=None) if d.kind == "cpu" else d
                       for d in devices]
            if ram is not None:
                warnings.append("ram: pool compartilhado com memória unificada; não contado separadamente")
            ram = None
        return HardwareInventory(tuple(devices), cpu_count, ram, unified, self.clock.now(), tuple(warnings))


def default_hardware_provider(clock: Optional[Clock] = None) -> CompositeHardwareProvider:
    """Providers reais (sem efeitos além de leitura: nvidia-smi, /proc, sysctl)."""
    from harness.hardware.cpu import CpuRamProvider
    from harness.hardware.nvidia import NvidiaSmiProvider
    from harness.hardware.unified import UnifiedMemoryProvider

    clock = clock or SystemClock()
    return CompositeHardwareProvider([NvidiaSmiProvider(clock=clock), UnifiedMemoryProvider(clock=clock),
                                      CpuRamProvider(clock=clock)], clock)


__all__ = ["CompositeHardwareProvider", "default_hardware_provider"]
