"""Validador sintático Python (VAL-02). Usa somente ast.parse.

Nível ``syntax``: não executa, não importa e não compila o artefato em
objeto executável. Sintaxe válida não comprova comportamento.
"""
from __future__ import annotations

import ast
import time
from typing import List

from harness.contracts.errors import ValidationLevel
from harness.contracts.protocols import CancelToken
from harness.contracts.result import Artifact, ValidationReport

VALIDATOR_ID = "python"


class PythonSyntaxValidator:
    validator_id = VALIDATOR_ID

    def __init__(self, *, max_bytes: int = 1_048_576, feature_version: tuple = (3, 10)) -> None:
        self.max_bytes = max_bytes
        self.feature_version = feature_version

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        cancel.raise_if_cancelled()
        errors: List[str] = []
        text = artifact.content
        if len(text.encode("utf-8")) > self.max_bytes:
            errors.append(f"entrada excede {self.max_bytes} bytes")
        elif not text.strip():
            errors.append("código vazio")
        else:
            try:
                ast.parse(text, filename="<artifact>", mode="exec", feature_version=self.feature_version)
            except SyntaxError as exc:
                errors.append(f"SyntaxError na linha {exc.lineno}, coluna {exc.offset}: {exc.msg}")
            except ValueError as exc:
                errors.append(f"código inválido: {exc}")
            except (RecursionError, MemoryError):
                errors.append("código excessivamente aninhado")
        return ValidationReport(not errors, ValidationLevel.SYNTAX, tuple(errors), VALIDATOR_ID,
                                int((time.monotonic() - start) * 1000))


__all__ = ["PythonSyntaxValidator", "VALIDATOR_ID"]
