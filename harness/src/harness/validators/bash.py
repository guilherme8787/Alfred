"""Validador sintático Bash (VAL-03): ``bash --noprofile --norc -n`` via stdin.

Ambiente mínimo (sem BASH_ENV/ENV/funções exportadas), timeout e captura
limitada. ``-n`` só lê comandos: substituições não são executadas. Bash
ausente resulta em indisponibilidade de validação (nível unchecked,
passed=false), nunca em aprovação.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

from harness.contracts.errors import ValidationLevel, sanitize_text
from harness.contracts.protocols import CancelToken
from harness.contracts.result import Artifact, ValidationReport

VALIDATOR_ID = "bash"
MIN_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
RunFn = Callable[[Sequence[str], bytes, Mapping[str, str], float], Tuple[Optional[int], str]]


def _run(argv: Sequence[str], stdin: bytes, env: Mapping[str, str], timeout_s: float) -> Tuple[Optional[int], str]:
    try:
        r = subprocess.run(list(argv), input=stdin, capture_output=True, env=dict(env), timeout=timeout_s,
                           shell=False)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    return r.returncode, r.stderr[:8192].decode("utf-8", "replace")


class BashSyntaxValidator:
    validator_id = VALIDATOR_ID

    def __init__(self, *, bash_path: Optional[str] = None, which: Callable[[str], Optional[str]] = shutil.which,
                 run: Optional[RunFn] = None, timeout_s: float = 10.0, max_bytes: int = 1_048_576) -> None:
        self.bash_path = bash_path
        self.which = which
        self.run = run or _run
        self.timeout_s = timeout_s
        self.max_bytes = max_bytes

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        cancel.raise_if_cancelled()

        def report(errors: List[str], level: ValidationLevel = ValidationLevel.SYNTAX) -> ValidationReport:
            return ValidationReport(not errors, level, tuple(errors), VALIDATOR_ID,
                                    int((time.monotonic() - start) * 1000))

        bash = self.bash_path or self.which("bash")
        if not bash:
            return report(["validation_unavailable: bash ausente; sintaxe não verificada"], ValidationLevel.UNCHECKED)
        data = artifact.content.encode("utf-8")
        if len(data) > self.max_bytes:
            return report([f"entrada excede {self.max_bytes} bytes"])
        if not artifact.content.strip():
            return report(["script vazio"])
        timeout = min(self.timeout_s, max(0.0, deadline - time.monotonic()))
        if timeout <= 0:
            return report(["validation_unavailable: sem tempo para bash -n"], ValidationLevel.UNCHECKED)
        try:
            code, stderr = self.run([bash, "--noprofile", "--norc", "-n"], data, MIN_ENV, timeout)
        except (FileNotFoundError, PermissionError):
            return report(["validation_unavailable: bash ausente; sintaxe não verificada"], ValidationLevel.UNCHECKED)
        if code is None:
            return report(["validation_unavailable: timeout em bash -n"], ValidationLevel.UNCHECKED)
        if code != 0:
            return report([sanitize_text(stderr.strip() or f"bash -n retornou {code}", 500)])
        return report([])


__all__ = ["BashSyntaxValidator", "VALIDATOR_ID", "MIN_ENV"]
