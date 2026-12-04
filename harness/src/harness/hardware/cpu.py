"""Descoberta de CPU e RAM disponíveis (HWD-02).

RAM disponível usa MemAvailable (Linux) — nunca MemTotal nem MemFree como
substituto. Valor desconhecido é null com aviso, nunca zero fictício.
"""
from __future__ import annotations

import os
import re
import sys
from typing import Callable, List, Optional, Sequence, Tuple

from harness.contracts.protocols import Clock, SystemClock
from harness.contracts.result import Device, HardwareInventory
from harness.hardware.nvidia import CommandFn, run_command

DEVICE_ID = "cpu:host"


def _read_text(path: str) -> str:
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        return fh.read()


def parse_meminfo(text: str) -> Tuple[Optional[int], Optional[int]]:
    """Retorna (MemAvailable MiB, MemTotal MiB)."""
    values = {}
    for line in text.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s*kB", line)
        if m:
            values[m.group(1)] = int(m.group(2))
    avail = values.get("MemAvailable")
    total = values.get("MemTotal")
    return (avail // 1024 if avail is not None else None, total // 1024 if total is not None else None)


def parse_vm_stat(text: str) -> Optional[int]:
    """macOS: páginas livres + inativas + especulativas, em MiB."""
    m = re.search(r"page size of (\d+) bytes", text)
    if not m:
        return None
    page = int(m.group(1))
    pages = 0
    found = False
    for key in ("Pages free", "Pages inactive", "Pages speculative"):
        km = re.search(rf"^{key}:\s+(\d+)\.", text, re.M)
        if km:
            pages += int(km.group(1))
            found = True
    return pages * page // (1024 * 1024) if found else None


class CpuRamProvider:
    def __init__(self, *, platform: Optional[str] = None, read_text: Callable[[str], str] = _read_text,
                 cpu_count: Optional[Callable[[], Optional[int]]] = None, command: Optional[CommandFn] = None,
                 clock: Optional[Clock] = None) -> None:
        self.platform = platform or sys.platform
        self.read_text = read_text
        self.cpu_count = cpu_count or self._default_cpu_count
        self.command = command or run_command
        self.clock = clock or SystemClock()

    @staticmethod
    def _default_cpu_count() -> Optional[int]:
        try:
            return len(os.sched_getaffinity(0))  # CPUs utilizáveis por este processo
        except (AttributeError, OSError):
            return os.cpu_count()

    def _linux(self, warnings: List[str]) -> Tuple[Optional[int], Optional[int], str]:
        try:
            avail, total = parse_meminfo(self.read_text("/proc/meminfo"))
        except PermissionError:
            warnings.append("ram: permissão negada em /proc/meminfo")
            return None, None, "procfs"
        except OSError:
            warnings.append("ram: /proc/meminfo indisponível")
            return None, None, "procfs"
        if avail is None:
            warnings.append("ram: MemAvailable ausente; RAM livre desconhecida")
        return avail, total, "procfs"

    def _darwin(self, warnings: List[str]) -> Tuple[Optional[int], Optional[int], str]:
        avail = total = None
        try:
            code, out, _ = self.command(["vm_stat"], 3.0)
            if code == 0:
                avail = parse_vm_stat(out)
            code, out, _ = self.command(["sysctl", "-n", "hw.memsize"], 3.0)
            if code == 0 and out.strip().isdigit():
                total = int(out.strip()) // (1024 * 1024)
        except (FileNotFoundError, PermissionError):
            pass
        if avail is None:
            warnings.append("ram: vm_stat indisponível; RAM livre desconhecida")
        return avail, total, "vm_stat"

    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory:
        warnings: List[str] = []
        if self.platform.startswith("linux"):
            avail, total, source = self._linux(warnings)
        elif self.platform == "darwin":
            avail, total, source = self._darwin(warnings)
        else:
            avail, total, source = None, None, "unsupported"
            warnings.append(f"ram: plataforma {self.platform} sem fonte confiável; valores desconhecidos")
        if avail is not None and total is not None and avail > total:
            warnings.append("ram: disponível > total; valores descartados")
            avail = None
        try:
            cpus = self.cpu_count()
        except Exception:
            cpus = None
        if cpus is None:
            warnings.append("cpu: contagem desconhecida")
        device = Device(DEVICE_ID, "cpu", avail, total, source)
        return HardwareInventory((device,), cpus, avail, None, self.clock.now(), tuple(warnings))


__all__ = ["CpuRamProvider", "parse_meminfo", "parse_vm_stat", "DEVICE_ID"]
