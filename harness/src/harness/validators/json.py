"""Validador JSON estrito (VAL-01). Nível ``syntax``; não executa nada.

Limites documentados: ``max_bytes`` (padrão 1 MiB, UTF-8) e ``max_depth``
(padrão 64 níveis de objetos/listas). Rejeita NaN/Infinity/-Infinity, chaves
duplicadas e texto após o documento. Diagnóstico com linha e coluna.
"""
from __future__ import annotations

import json as _json
import time
from typing import Any, List

from harness.contracts.errors import ValidationLevel
from harness.contracts.protocols import CancelToken
from harness.contracts.result import Artifact, ValidationReport

VALIDATOR_ID = "json"
DEFAULT_MAX_BYTES = 1_048_576
DEFAULT_MAX_DEPTH = 64


class _Reject(ValueError):
    pass


def _no_constants(name: str) -> Any:
    raise _Reject(f"constante não permitida em JSON estrito: {name}")


def _no_duplicates(pairs: List) -> dict:
    out = {}
    for k, v in pairs:
        if k in out:
            raise _Reject(f"chave duplicada: {k!r}")
        out[k] = v
    return out


def _depth(value: Any, limit: int) -> int:
    stack = [(value, 1)]
    deepest = 0
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            if deepest > limit:
                return deepest
            stack.extend((c, d + 1) for c in (v.values() if isinstance(v, dict) else v))
    return deepest


class JsonValidator:
    validator_id = VALIDATOR_ID

    def __init__(self, *, max_bytes: int = DEFAULT_MAX_BYTES, max_depth: int = DEFAULT_MAX_DEPTH) -> None:
        self.max_bytes, self.max_depth = max_bytes, max_depth

    def parse(self, text: str) -> Any:
        return _json.loads(text, parse_constant=_no_constants, object_pairs_hook=_no_duplicates)

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        cancel.raise_if_cancelled()

        def report(errors: List[str]) -> ValidationReport:
            return ValidationReport(not errors, ValidationLevel.SYNTAX, tuple(errors), VALIDATOR_ID,
                                    int((time.monotonic() - start) * 1000))

        text = artifact.content
        size = len(text.encode("utf-8"))
        if size > self.max_bytes:
            return report([f"entrada excede {self.max_bytes} bytes ({size})"])
        if not text.strip():
            return report(["JSON vazio"])
        try:
            value = self.parse(text)
        except _json.JSONDecodeError as exc:
            return report([f"JSON inválido na linha {exc.lineno}, coluna {exc.colno}: {exc.msg}"])
        except _Reject as exc:
            return report([str(exc)])
        except RecursionError:
            return report([f"profundidade excede {self.max_depth}"])
        depth = _depth(value, self.max_depth)
        if depth > self.max_depth:
            return report([f"profundidade excede {self.max_depth}"])
        return report([])


__all__ = ["JsonValidator", "VALIDATOR_ID", "DEFAULT_MAX_BYTES", "DEFAULT_MAX_DEPTH"]
