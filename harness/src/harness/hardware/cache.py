"""Cache do inventário de hardware com TTL monotônico (HWD-05).

* TTL medido no relógio monotônico injetado.
* ``refresh=True`` (usado antes de reservar) sempre consulta os providers.
* Single-flight: leitores concorrentes aguardam a mesma atualização; nenhum
  inventário parcial é publicado durante a atualização.
* Falha de atualização após um snapshot anterior não transforma dado antigo em
  memória livre atual: o fallback tem memória livre desconhecida (null).
"""
from __future__ import annotations

import dataclasses
import threading
from typing import Optional

from harness.contracts.protocols import Clock, HardwareProvider, SystemClock
from harness.contracts.result import HardwareInventory

STALE_WARNING = "inventário desatualizado: atualização falhou; memória livre desconhecida"


def _stale_copy(inv: HardwareInventory, reason: str) -> HardwareInventory:
    devices = tuple(dataclasses.replace(d, free_mib=None) for d in inv.devices)
    return dataclasses.replace(inv, devices=devices, ram_available_mib=None, unified_available_mib=None,
                               warnings=inv.warnings + (STALE_WARNING, reason))


class CachedHardwareProvider:
    def __init__(self, inner: HardwareProvider, *, ttl_s: float = 30.0, clock: Optional[Clock] = None,
                 wait_slice_s: float = 0.01) -> None:
        if ttl_s <= 0:
            raise ValueError("ttl_s deve ser > 0")
        self.inner = inner
        self.ttl_s = ttl_s
        self.clock = clock or SystemClock()
        self._cond = threading.Condition()
        self._snapshot: Optional[HardwareInventory] = None
        self._taken_at: Optional[float] = None
        self._generation = 0
        self._refreshing = False
        self._wait_slice = wait_slice_s
        self.refresh_count = 0

    def invalidate(self) -> None:
        with self._cond:
            self._snapshot = None
            self._taken_at = None

    def _fresh(self) -> bool:
        return self._snapshot is not None and self._taken_at is not None and \
            self.clock.monotonic() - self._taken_at < self.ttl_s

    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory:
        with self._cond:
            if not refresh and self._fresh():
                return self._snapshot  # type: ignore[return-value]
            if self._refreshing:
                gen = self._generation
                while self._refreshing and self._generation == gen:
                    if self.clock.monotonic() >= deadline:
                        break
                    self._cond.wait(self._wait_slice)
                if self._generation != gen and self._snapshot is not None:
                    return self._snapshot
                if self._refreshing:  # deadline esgotado aguardando
                    base = self._snapshot
                    return _stale_copy(base, "deadline esgotado aguardando atualização") if base else \
                        HardwareInventory((), None, None, None, self.clock.now(), (STALE_WARNING,))
            self._refreshing = True
            previous = self._snapshot
        new: Optional[HardwareInventory] = None
        failure = None
        try:
            new = self.inner.inventory(refresh=True, deadline=deadline)
        except Exception as exc:  # sem publicação parcial
            failure = f"falha {type(exc).__name__}"
        with self._cond:
            self._refreshing = False
            self.refresh_count += 1
            if new is not None:
                self._snapshot, self._taken_at = new, self.clock.monotonic()
                self._generation += 1
                self._cond.notify_all()
                return new
            self._generation += 1
            self._cond.notify_all()
            if previous is not None:
                return _stale_copy(previous, failure or "falha")
            return HardwareInventory((), None, None, None, self.clock.now(), (STALE_WARNING, failure or "falha"))


__all__ = ["CachedHardwareProvider", "STALE_WARNING"]
