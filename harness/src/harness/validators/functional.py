"""Validação por schema versionado e testes funcionais isolados (VAL-05).

* SchemaValidator: subconjunto declarado de JSON Schema, versionado e
  escolhido pelo operador; keywords não suportadas tornam o schema
  incompatível (falha na configuração, não aprovação silenciosa). Nível schema.
* FunctionalTestValidator: executa testes do operador contra o artefato
  SOMENTE via Sandbox (EXC-05). Sandbox ausente => indisponível, nunca host.
  Nível functional.
* LayeredValidator: syntax → schema → functional; o nível reportado é o da
  camada que falhou ou o da última aprovada, sem confundir níveis.
"""
from __future__ import annotations

import dataclasses
import json
import time
from typing import Any, List, Mapping, Optional, Sequence

from harness.contracts.errors import ErrorCode, HarnessError, ValidationLevel, sanitize_text
from harness.contracts.protocols import CancelToken, Sandbox, Validator
from harness.contracts.result import Artifact, ValidationReport

SCHEMA_FORMAT = "harness-json-schema-subset/1"
SUPPORTED_KEYWORDS = frozenset({"type", "properties", "required", "additionalProperties", "items", "enum", "const",
                                "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems",
                                "description", "title"})
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


@dataclasses.dataclass(frozen=True)
class SchemaDefinition:
    schema_id: str
    version: str
    schema: Mapping[str, Any]
    format: str = SCHEMA_FORMAT


def _check_schema(node: Any, path: str = "#") -> None:
    if not isinstance(node, Mapping):
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"schema incompatível em {path}: objeto esperado")
    unknown = set(node) - SUPPORTED_KEYWORDS
    if unknown:
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"schema incompatível em {path}: keywords {sorted(unknown)}")
    for key, sub in (node.get("properties") or {}).items():
        _check_schema(sub, f"{path}/properties/{key}")
    if "items" in node:
        _check_schema(node["items"], f"{path}/items")
    if isinstance(node.get("additionalProperties"), Mapping):
        _check_schema(node["additionalProperties"], f"{path}/additionalProperties")


def _type_ok(value: Any, t: str) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    py = _TYPES.get(t)
    return py is not None and isinstance(value, py) and not (py is not bool and isinstance(value, bool))


def _validate(value: Any, schema: Mapping[str, Any], path: str, errors: List[str]) -> None:
    if len(errors) > 50:
        return
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(value, t) for t in types):
            errors.append(f"{path}: tipo esperado {types}")
            return
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: valor diferente de const")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: valor fora do enum")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: menor que {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: maior que {schema['maximum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string curta")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string longa")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: itens insuficientes")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: itens demais")
        if "items" in schema:
            for i, item in enumerate(value):
                _validate(item, schema["items"], f"{path}/{i}", errors)
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: campo obrigatório ausente '{req}'")
        for k, v in value.items():
            if k in props:
                _validate(v, props[k], f"{path}/{k}", errors)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: campo não permitido '{k}'")
            elif isinstance(schema.get("additionalProperties"), Mapping):
                _validate(v, schema["additionalProperties"], f"{path}/{k}", errors)


def _strict_constant(name: str) -> Any:
    raise ValueError(f"constante não permitida: {name}")


class SchemaValidator:
    def __init__(self, definition: SchemaDefinition, *, expected_version: Optional[str] = None) -> None:
        if definition.format != SCHEMA_FORMAT:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"formato de schema incompatível: {definition.format}")
        if expected_version is not None and definition.version != expected_version:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG,
                                  f"versão de schema {definition.version} != {expected_version} selecionada")
        _check_schema(definition.schema)
        self.definition = definition
        self.validator_id = f"schema:{definition.schema_id}@{definition.version}"

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        cancel.raise_if_cancelled()
        try:
            value = json.loads(artifact.content, parse_constant=_strict_constant)
        except ValueError as exc:
            return ValidationReport(False, ValidationLevel.SYNTAX, (f"JSON inválido: {exc}",), self.validator_id,
                                    int((time.monotonic() - start) * 1000))
        errors: List[str] = []
        _validate(value, self.definition.schema, "#", errors)
        return ValidationReport(not errors, ValidationLevel.SCHEMA, tuple(errors), self.validator_id,
                                int((time.monotonic() - start) * 1000))


class FunctionalTestValidator:
    def __init__(self, validator_id: str, sandbox: Sandbox, *, command: Sequence[str],
                 test_files: Mapping[str, bytes], artifact_filename: str = "artifact.py") -> None:
        if artifact_filename in test_files:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "nome do artefato colide com arquivo de teste")
        if not command:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "comando de teste obrigatório")
        self.validator_id = validator_id
        self.sandbox = sandbox
        self.command = list(command)
        self.test_files = dict(test_files)
        self.artifact_filename = artifact_filename

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        start = time.monotonic()
        cancel.raise_if_cancelled()

        def rep(passed: bool, level: ValidationLevel, errors: Sequence[str]) -> ValidationReport:
            return ValidationReport(passed, level, tuple(errors), self.validator_id,
                                    int((time.monotonic() - start) * 1000))

        if self.sandbox is None or not self.sandbox.available():
            return rep(False, ValidationLevel.UNCHECKED,
                       ["sandbox_unavailable: testes funcionais não executados (host proibido)"])
        files = {**self.test_files, self.artifact_filename: artifact.content.encode("utf-8")}
        try:
            result = self.sandbox.run(self.command, files, deadline=deadline, cancel=cancel)
        except HarnessError as exc:
            if exc.info.code is ErrorCode.CANCELLED:
                raise
            return rep(False, ValidationLevel.UNCHECKED, [f"{exc.info.code.value}: {exc.info.message_sanitized}"])
        if result.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "validação funcional cancelada")
        if result.timed_out:
            return rep(False, ValidationLevel.FUNCTIONAL, ["timeout dos testes funcionais"])
        if result.exit_code != 0:
            detail = sanitize_text((result.stderr or result.stdout)[-400:], 400)
            return rep(False, ValidationLevel.FUNCTIONAL, [f"testes falharam (código {result.exit_code}): {detail}"])
        return rep(True, ValidationLevel.FUNCTIONAL, [])


class LayeredValidator:
    def __init__(self, validator_id: str, stages: Sequence[Validator]) -> None:
        if not stages:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "ao menos uma camada")
        self.validator_id, self.stages = validator_id, list(stages)

    def validate(self, artifact: Artifact, *, deadline: float, cancel: CancelToken) -> ValidationReport:
        report: Optional[ValidationReport] = None
        for stage in self.stages:
            report = stage.validate(artifact, deadline=deadline, cancel=cancel)
            if not report.passed:
                return report
        assert report is not None
        return report


__all__ = ["SchemaDefinition", "SchemaValidator", "FunctionalTestValidator", "LayeredValidator",
           "SCHEMA_FORMAT", "SUPPORTED_KEYWORDS"]
