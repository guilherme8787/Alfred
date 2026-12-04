"""Registro de validadores (VAL-04).

* Validadores são objetos/callbacks confiáveis injetados por código; nunca são
  resolvidos por nome importável vindo de configuração, prompt ou payload.
* IDs únicos (duplicata rejeitada); exceções de callback viram relatório de
  falha sanitizado (cancelamento é preservado).
* Modo ``none`` só verifica presença e retorna ``unchecked``: o resultado
  nunca é valid=true.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Callable, Dict, Mapping, Optional, Union

from harness.contracts.errors import ErrorCode, HarnessError, ValidationLevel, ValidatorMode
from harness.contracts.protocols import CancelToken, Validator
from harness.contracts.result import Artifact, ValidationReport

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
CallbackResult = Union[bool, ValidationReport]


class NoneValidator:
    validator_id = "none"

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        cancel.raise_if_cancelled()
        present = bool(artifact.content.strip())
        return ValidationReport(present, ValidationLevel.UNCHECKED, () if present else ("artefato vazio",), "none", 0)


class UnavailableValidator:
    def __init__(self, validator_id: str, reason: str) -> None:
        self.validator_id, self.reason = validator_id, reason

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        return ValidationReport(False, ValidationLevel.UNCHECKED, (f"validation_unavailable: {self.reason}",),
                                self.validator_id, 0)


class FunctionValidator:
    """Adapta callback confiável (artifact) -> bool | ValidationReport."""

    def __init__(self, validator_id: str, fn: Callable[[Artifact], CallbackResult],
                 level: ValidationLevel = ValidationLevel.SCHEMA) -> None:
        if not callable(fn) or isinstance(fn, str):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "callback de validação deve ser objeto chamável")
        self.validator_id, self.fn, self.level = validator_id, fn, ValidationLevel(level)

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        out = self.fn(artifact)
        if isinstance(out, ValidationReport):
            return out
        if not isinstance(out, bool):
            raise TypeError("callback deve retornar bool ou ValidationReport")
        return ValidationReport(out, self.level, () if out else ("validação customizada reprovou",),
                                self.validator_id, int((time.monotonic() - start) * 1000))


class SafeValidator:
    """Wrapper: normaliza exceções e respostas inválidas em relatório de falha."""

    def __init__(self, validator_id: str, inner: Validator) -> None:
        self.validator_id, self.inner = validator_id, inner

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        cancel.raise_if_cancelled()
        start = time.monotonic()
        try:
            report = self.inner.validate(artifact, deadline=deadline, cancel=cancel)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.CANCELLED or cancel.cancelled:
                raise
            return self._fail(f"{exc.info.code.value}: {exc.info.message_sanitized}", start)
        except Exception as exc:
            if cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "validação cancelada") from None
            return self._fail(f"falha do validador: {type(exc).__name__}", start)
        if not isinstance(report, ValidationReport):
            return self._fail("validador retornou relatório inválido", start)
        return report

    def _fail(self, message: str, start: float) -> ValidationReport:
        return ValidationReport(False, ValidationLevel.UNCHECKED, (message,), self.validator_id,
                                int((time.monotonic() - start) * 1000))


class ValidatorRegistryImpl:
    """Implementa ValidatorRegistry."""

    def __init__(self, builtins: Optional[Mapping[ValidatorMode, Validator]] = None) -> None:
        self._builtins: Dict[ValidatorMode, Validator] = {}
        for mode, v in (builtins or {}).items():
            mode = ValidatorMode(mode)
            if mode in (ValidatorMode.NONE, ValidatorMode.CUSTOM):
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, "builtins só para json/python/bash")
            self._builtins[mode] = self._check(v)
        self._custom: Dict[str, Validator] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _check(v: object) -> Validator:
        if isinstance(v, str) or not callable(getattr(v, "validate", None)):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG,
                                  "validador deve ser objeto confiável com validate(); nomes importáveis não são aceitos")
        return v  # type: ignore[return-value]

    def register(self, validator_id: str, validator: Validator) -> None:
        if not isinstance(validator_id, str) or not _ID.match(validator_id) or validator_id in ("none",):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "validator_id inválido")
        v = self._check(validator)
        with self._lock:
            if validator_id in self._custom:
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"validator_id duplicado: {validator_id}")
            self._custom[validator_id] = v

    def register_callable(self, validator_id: str, fn: Callable[[Artifact], CallbackResult],
                          level: ValidationLevel = ValidationLevel.SCHEMA) -> None:
        self.register(validator_id, FunctionValidator(validator_id, fn, level))

    def resolve(self, mode: ValidatorMode, validator_id: Optional[str]) -> Validator:
        mode = ValidatorMode(mode)
        if mode is ValidatorMode.NONE:
            return NoneValidator()
        if validator_id is not None:
            with self._lock:
                v = self._custom.get(validator_id)
            if v is None:
                raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"validator_id não registrado: {validator_id}")
            return SafeValidator(validator_id, v)
        if mode is ValidatorMode.CUSTOM:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "modo custom exige validator_id registrado")
        builtin = self._builtins.get(mode)
        if builtin is None:
            return UnavailableValidator(mode.value, f"validador {mode.value} não configurado")
        return SafeValidator(mode.value, builtin)


__all__ = ["ValidatorRegistryImpl", "NoneValidator", "UnavailableValidator", "FunctionValidator", "SafeValidator"]
