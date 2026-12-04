"""Reservas atômicas de memória por dispositivo com TTL (RTM-05)."""
from __future__ import annotations

import dataclasses
import threading
import uuid
from typing import Callable, Dict, List, Optional

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import Clock, SystemClock


@dataclasses.dataclass(frozen=True)
class Reservation:
    reservation_id: str
    device_id: str
    mib: int
    model_key: str
    expires_at_mono: float


class ReservationManager:
    def __init__(self, clock: Optional[Clock] = None, ttl_s: float = 600.0,
                 id_factory: Callable[[], str] = lambda: "res-" + uuid.uuid4().hex) -> None:
        if ttl_s <= 0:
            raise ValueError("ttl_s deve ser > 0")
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._ids = id_factory
        self._lock = threading.Lock()
        self._active: Dict[str, Reservation] = {}
        self.released: List[str] = []

    def _purge(self) -> None:
        now = self.clock.monotonic()
        for rid in [r for r, res in self._active.items() if res.expires_at_mono <= now]:
            del self._active[rid]

    def reserved_on(self, device_id: str) -> int:
        with self._lock:
            self._purge()
            return sum(r.mib for r in self._active.values() if r.device_id == device_id)

    def reserve(self, device_id: str, mib: int, capacity_mib: int, model_key: str) -> Reservation:
        """Reserva atômica: soma das reservas ativas + pedido <= capacidade observada."""
        if mib <= 0:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "reserva deve ser > 0 MiB")
        with self._lock:
            self._purge()
            used = sum(r.mib for r in self._active.values() if r.device_id == device_id)
            if used + mib > capacity_mib:
                raise HarnessError.of(ErrorCode.RESOURCE_EXHAUSTED,
                                      f"{device_id}: {mib} MiB não cabem (livre {capacity_mib}, reservado {used})")
            res = Reservation(self._ids(), device_id, mib, model_key, self.clock.monotonic() + self.ttl_s)
            self._active[res.reservation_id] = res
            return res

    def release(self, reservation_id: str) -> bool:
        """Idempotente: liberar duas vezes ou após expirar não falha."""
        with self._lock:
            found = self._active.pop(reservation_id, None) is not None
            self.released.append(reservation_id)
            return found

    def active(self) -> List[Reservation]:
        with self._lock:
            self._purge()
            return list(self._active.values())


__all__ = ["Reservation", "ReservationManager"]
