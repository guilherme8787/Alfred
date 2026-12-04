"""Descoberta de GPUs NVIDIA via nvidia-smi (HWD-01).

Um Device por GPU, memória em MiB por dispositivo e fonte registrada. Nunca
soma VRAM entre GPUs. Ferramenta ausente, timeout ou saída malformada geram
inventário parcial com avisos, não erro fatal nem valores inventados.
"""
from __future__ import annotations

import os
import subprocess
from typing import Callable, List, Optional, Sequence, Tuple

from harness.contracts.protocols import Clock, SystemClock
from harness.contracts.result import Device, HardwareInventory

SOURCE = "nvidia-smi"
QUERY_ARGS = ("--query-gpu=index,uuid,name,memory.total,memory.free", "--format=csv,noheader,nounits")

#: (argv, timeout_s) -> (exit_code | None em timeout, stdout, stderr); FileNotFoundError se ausente.
CommandFn = Callable[[Sequence[str], float], Tuple[Optional[int], str, str]]


def run_command(argv: Sequence[str], timeout_s: float) -> Tuple[Optional[int], str, str]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C"}
    try:
        r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout_s, env=env, shell=False)
    except subprocess.TimeoutExpired:
        return None, "", "timeout"
    return r.returncode, r.stdout, r.stderr


def _mib(value: str) -> Optional[int]:
    value = value.strip()
    if not value or value.upper() in ("[N/A]", "N/A", "[NOT SUPPORTED]"):
        return None
    number = int(float(value))
    if number < 0:
        raise ValueError("memória negativa")
    return number


def parse_nvidia_smi(text: str) -> Tuple[List[Device], List[str]]:
    devices: List[Device] = []
    warnings: List[str] = []
    seen = set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 5:
            warnings.append(f"nvidia-smi: linha {n} malformada ignorada")
            continue
        index, uuid, _name, total_s, free_s = parts
        try:
            total, free = _mib(total_s), _mib(free_s)
        except ValueError:
            warnings.append(f"nvidia-smi: memória ilegível na linha {n}")
            continue
        if total is not None and free is not None and free > total:
            warnings.append(f"nvidia-smi: memória livre > total na GPU {index}; livre desconhecida")
            free = None
        ident = uuid if uuid and uuid.upper() not in ("[N/A]", "N/A") else f"index{index}"
        dev_id = f"gpu:nvidia:{ident}"
        if dev_id in seen:
            warnings.append(f"nvidia-smi: GPU duplicada {ident} ignorada")
            continue
        seen.add(dev_id)
        devices.append(Device(dev_id, "gpu", free, total, SOURCE))
    return devices, warnings


class NvidiaSmiProvider:
    """HardwareProvider apenas para GPUs NVIDIA (demais campos null)."""

    def __init__(self, command: Optional[CommandFn] = None, clock: Optional[Clock] = None,
                 timeout_s: float = 5.0, executable: str = "nvidia-smi") -> None:
        self.command = command or run_command
        self.clock = clock or SystemClock()
        self.timeout_s = timeout_s
        self.executable = executable

    def inventory(self, *, refresh: bool, deadline: float) -> HardwareInventory:
        warnings: List[str] = []
        devices: List[Device] = []
        timeout = min(self.timeout_s, max(0.0, deadline - self.clock.monotonic()))
        if timeout <= 0:
            warnings.append("nvidia-smi: sem tempo para consulta")
        else:
            try:
                code, out, _err = self.command([self.executable, *QUERY_ARGS], timeout)
            except (FileNotFoundError, PermissionError):
                code, out = -1, ""
                warnings.append("nvidia-smi ausente ou sem permissão; GPUs NVIDIA desconhecidas")
            else:
                if code is None:
                    warnings.append("nvidia-smi: timeout; GPUs NVIDIA desconhecidas")
                elif code != 0:
                    warnings.append(f"nvidia-smi: código {code}; GPUs NVIDIA desconhecidas")
                else:
                    devices, parse_warnings = parse_nvidia_smi(out)
                    warnings += parse_warnings
        return HardwareInventory(tuple(devices), None, None, None, self.clock.now(), tuple(warnings))


__all__ = ["NvidiaSmiProvider", "parse_nvidia_smi", "run_command", "SOURCE", "QUERY_ARGS"]
