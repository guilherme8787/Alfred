"""Memória unificada (HWD-03).

Só anuncia memória unificada com fonte confiável: hoje Apple Silicon
(``sysctl hw.optional.arm64 == 1``), capacidade por ``hw.memsize`` e
disponibilidade medida por ``vm_stat``. Sem fonte: unsupported (nenhum
dispositivo, aviso). A RAM do host é o mesmo pool; este provider não a
reporta separadamente para evitar contagem dupla.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Callable, List, Optional, Sequence, Tuple

from harness.contracts.protocols import Clock, SystemClock
from harness.contracts.result import Device, HardwareInventory

DEVICE_ID = "unified:host"
SOURCE = "sysctl+vm_stat"
CommandFn = Callable[[Sequence[str], float], Tuple[Optional[int], str, str]]


def _run(argv: Sequence[str], timeout_s: float) -> Tuple[Optional[int], str, str]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"), "LC_ALL": "C"}
    try:
        r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired:
        return None, "", "timeout"
    return r.returncode, r.stdout, r.stderr


def _available_from_vm_stat(text: str) -> Optional[int]:
    m = re.search(r"page size of (\d+) bytes", text)
    if not m:
        return None
    page, pages, found = int(m.group(1)), 0, False
    for key in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        km = re.search(rf"^{key}:\s+(\d+)\.", text, re.M)
        if km:
            pages += int(km.group(1))
            found = True
    return pages * page // (1024 * 1024) if found else None


class UnifiedMemoryProvider:
    def __init__(self, *, platform: Optional[str] = None, command: Optional[CommandFn] = None,
                 clock: Optional[Clock] = None, timeout_s: float = 3.0) -> None:
        self.platform = platform or sys.platform
        self.command = command or _run
        self.clock = clock or SystemClock()
        self.timeout_s = timeout_s

    def _cmd(self, argv: Sequence[str]) -> Optional[str]:
        try:
            code, out, _ = self.command(argv, self.timeout_s)
        except (FileNotFoundError, PermissionError):
            return None
        return out if code == 0 else None

    def detect(self) -> Tuple[Optional[Device], List[str]]:
        if self.platform != "darwin":
            return None, [f"unified: sem fonte confiável em {self.platform}; unsupported"]
        arm = self._cmd(["sysctl", "-n", "hw.optional.arm64"])
        if arm is None or arm.strip() != "1":
            return None, ["unified: hardware não confirmado como Apple Silicon; memória dedicada/unsupported"]
        warnings: List[str] = []
        total_s = self._cmd(["sysctl", "-n", "hw.memsize"])
        total = int(total_s.strip()) // (1024 * 1024) if total_s and total_s.strip().isdigit() else None
        vm = self._cmd(["vm_stat"])
        free = _available_from_vm_stat(vm) if vm else None
        if total is None:
            warnings.append("unified: capacidade desconhecida")
        if free is None:
            warnings.append("unified: disponibilidade desconhecida (vm_stat)")
        if free is not None and total is not None and free > total:
            warnings.append("unified: disponível > total; descartado")
            free = None
        return Device(DEVICE_ID, "unified", free, total, SOURCE), warnings

    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory:
        device, warnings = self.detect()
        if device is None:
            return HardwareInventory((), None, None, None, self.clock.now(), tuple(warnings))
        warnings.append("unified: RAM do host é o mesmo pool; não somar com RAM/CPU")
        return HardwareInventory((device,), None, None, device.free_mib, self.clock.now(), tuple(warnings))


__all__ = ["UnifiedMemoryProvider", "DEVICE_ID", "SOURCE"]
