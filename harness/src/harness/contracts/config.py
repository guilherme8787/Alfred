"""HarnessConfig imutável e serializável (FND-02, contrato 1.1).

A configuração é dado puro: nenhum callable, URL ou caminho vem de saída de
modelo. Endpoints de runtime formam uma allowlist local (loopback) definida
pelo operador. Budgets (tempo, chamadas e custo) são da conversa e incluem
consultas filhas criadas por escolha explícita do usuário.
"""
from __future__ import annotations

import dataclasses
import ipaddress
import json
import math
import re
from typing import Any, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from harness.contracts.errors import (
    SCHEMA_VERSION, CliKind, ErrorCode, HarnessError, Tier, ValidatorMode,
    check_schema_version, record_from_dict, to_jsonable,
)

RUNTIME_KINDS = ("ollama", "lmstudio", "vllm")
TARGET_KINDS = ("frontier_cli", "local_runtime")
SEMANTIC_SCOPES = ("always", "suspicious_only")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
_ENV = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_LOCAL_HOSTS = {"localhost"}


def is_remote_model_id(model_id: str) -> bool:
    """Modelos Ollama ``*:cloud``/``*-cloud`` rodam fora da máquina."""
    tag = (model_id or "").lower().rsplit(":", 1)
    return (len(tag) == 2 and (tag[1] == "cloud" or tag[1].endswith("-cloud"))) or tag[0].endswith("-cloud")


def _fail(message: str) -> None:
    raise HarnessError.of(ErrorCode.INVALID_CONFIG, message)


def _check_int(name: str, value: Any, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        _fail(f"{name} deve ser inteiro >= {minimum}")


def _check_positive(name: str, value: Any, *, allow_zero: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or value < 0 or (value == 0 and not allow_zero):
        _fail(f"{name} deve ser número {'>= 0' if allow_zero else '> 0'}")


def _check_id(name: str, value: Any) -> None:
    if not isinstance(value, str) or not _ID.match(value):
        _fail(f"{name} inválido")


def _check_str_tuple(name: str, value: Any) -> None:
    if not isinstance(value, tuple) or not all(isinstance(v, str) and v.strip() for v in value):
        _fail(f"{name} deve ser lista de strings não vazias")


def is_loopback_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # porta inválida levanta ValueError
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if parts.username or parts.password or parts.query or parts.fragment:
        return False
    if host.lower() in _LOCAL_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclasses.dataclass(frozen=True)
class RuntimeEndpoint:
    """Endpoint local autorizado pelo operador. api_key_env é o NOME da variável."""

    endpoint_id: str
    runtime: str
    base_url: str
    api_key_env: Optional[str] = None
    models: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _check_id("runtime_endpoints.endpoint_id", self.endpoint_id)
        if self.runtime not in RUNTIME_KINDS:
            _fail(f"runtime deve ser um de {RUNTIME_KINDS}")
        if not isinstance(self.base_url, str) or not is_loopback_url(self.base_url):
            _fail(f"endpoint {self.endpoint_id}: somente URL local (loopback) sem credenciais é permitida")
        if self.api_key_env is not None and (not isinstance(self.api_key_env, str)
                                             or not _ENV.match(self.api_key_env)):
            _fail("api_key_env deve ser nome de variável de ambiente, não o segredo")
        object.__setattr__(self, "models", tuple(self.models))
        _check_str_tuple("runtime_endpoints.models", self.models)


@dataclasses.dataclass(frozen=True)
class ModelRequirements:
    context_tokens: Optional[int] = None
    capabilities: Tuple[str, ...] = ()
    quantization: Optional[str] = None
    estimated_memory_mib: Optional[int] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", tuple(self.capabilities))
        _check_str_tuple("model_requirements.capabilities", self.capabilities)
        if self.context_tokens is not None:
            _check_int("model_requirements.context_tokens", self.context_tokens, 1)
        if self.estimated_memory_mib is not None:
            _check_int("model_requirements.estimated_memory_mib", self.estimated_memory_mib, 1)
        if self.quantization is not None and (not isinstance(self.quantization, str) or not self.quantization):
            _fail("model_requirements.quantization inválida")


@dataclasses.dataclass(frozen=True)
class Permissions:
    """Permissões da solicitação. Escolher outro modelo nunca as altera."""

    generation: bool = True
    tools: bool = False
    code_execution: bool = False
    network: bool = False

    def __post_init__(self) -> None:
        for f in dataclasses.fields(self):
            if not isinstance(getattr(self, f.name), bool):
                _fail(f"permissions.{f.name} deve ser booleano")


@dataclasses.dataclass(frozen=True)
class RefusalDetectorConfig:
    """Classificador semântico local opcional; sem instalação automática.

    model_id=None desativa a etapa semântica: valem marcadores estruturados e
    heurísticas, e suspeita não confirmada vira ``uncertain``.
    """

    model_id: Optional[str] = None
    endpoint_id: Optional[str] = None
    timeout_s: float = 15.0
    confidence_threshold: float = 0.8
    max_input_chars: int = 8000
    max_output_tokens: int = 128
    soft_window_chars: int = 300
    semantic_scope: str = "always"

    def __post_init__(self) -> None:
        if self.model_id is not None and (not isinstance(self.model_id, str) or not self.model_id.strip()):
            _fail("refusal_detector.model_id inválido")
        if self.endpoint_id is not None:
            _check_id("refusal_detector.endpoint_id", self.endpoint_id)
        if self.model_id is not None and is_remote_model_id(self.model_id):
            _fail("refusal_detector.model_id roda fora da máquina; o classificador recebe a pergunta e "
                  "a resposta e precisa ser local")
        if self.model_id is not None and self.endpoint_id is None:
            _fail("refusal_detector.endpoint_id é obrigatório quando model_id é configurado")
        _check_positive("refusal_detector.timeout_s", self.timeout_s)
        if isinstance(self.confidence_threshold, bool) or not isinstance(self.confidence_threshold, (int, float)) \
                or not 0.5 <= self.confidence_threshold <= 1.0:
            _fail("refusal_detector.confidence_threshold deve estar em [0.5, 1.0]")
        _check_int("refusal_detector.max_input_chars", self.max_input_chars, 256)
        _check_int("refusal_detector.max_output_tokens", self.max_output_tokens, 16)
        _check_int("refusal_detector.soft_window_chars", self.soft_window_chars, 1)
        if self.semantic_scope not in SEMANTIC_SCOPES:
            _fail(f"refusal_detector.semantic_scope deve ser um de {SEMANTIC_SCOPES}")


@dataclasses.dataclass(frozen=True)
class ChoiceTargetConfig:
    """Destino oferecido em "Consultar outra IA"; vem só da configuração confiável."""

    target_id: str
    kind: str
    label: str
    external_send: bool
    cli: Optional[CliKind] = None
    endpoint_id: Optional[str] = None
    model_id: Optional[str] = None
    cost_per_call_usd: Optional[float] = None  # None = custo desconhecido (nunca zero implícito)

    def __post_init__(self) -> None:
        _check_id("choice_targets.target_id", self.target_id)
        if self.kind not in TARGET_KINDS:
            _fail(f"choice_targets.kind deve ser um de {TARGET_KINDS}")
        if not isinstance(self.label, str) or not self.label.strip():
            _fail("choice_targets.label obrigatório")
        if not isinstance(self.external_send, bool):
            _fail("choice_targets.external_send deve ser booleano")
        if self.kind == "frontier_cli":
            if self.cli is None:
                _fail("destino frontier_cli exige cli")
            object.__setattr__(self, "cli", CliKind(self.cli))
            if not self.external_send:
                _fail("destino frontier_cli envia dados a fornecedor externo: external_send=true")
        else:
            if self.endpoint_id is None or not self.model_id:
                _fail("destino local_runtime exige endpoint_id e model_id")
            if is_remote_model_id(self.model_id) and not self.external_send:
                _fail(f"destino {self.target_id}: modelo {self.model_id} roda fora da máquina; external_send=true")
            _check_id("choice_targets.endpoint_id", self.endpoint_id)
        if self.cost_per_call_usd is not None:
            _check_positive("choice_targets.cost_per_call_usd", self.cost_per_call_usd, allow_zero=True)


@dataclasses.dataclass(frozen=True)
class ResourcePolicy:
    memory_margin_mib: int = 1024
    kv_cache_mib_per_1k_tokens: float = 128.0
    reservation_ttl_s: float = 600.0
    inventory_ttl_s: float = 30.0
    allow_cpu: bool = True

    def __post_init__(self) -> None:
        _check_int("resources.memory_margin_mib", self.memory_margin_mib, 0)
        _check_positive("resources.kv_cache_mib_per_1k_tokens", self.kv_cache_mib_per_1k_tokens, allow_zero=True)
        _check_positive("resources.reservation_ttl_s", self.reservation_ttl_s)
        _check_positive("resources.inventory_ttl_s", self.inventory_ttl_s)
        if not isinstance(self.allow_cpu, bool):
            _fail("resources.allow_cpu deve ser booleano")


@dataclasses.dataclass(frozen=True)
class HarnessConfig:
    schema_version: int = SCHEMA_VERSION
    cli: CliKind = CliKind.CLAUDE
    tier: Tier = Tier.AUTO
    max_retries: int = 2
    timeout_s: float = 120.0
    total_budget_s: Optional[float] = None
    max_calls: Optional[int] = None
    max_output_bytes: int = 1_048_576
    max_cost_usd: Optional[float] = None
    validator_mode: ValidatorMode = ValidatorMode.NONE
    validator_id: Optional[str] = None
    runtime_endpoints: Tuple[RuntimeEndpoint, ...] = ()
    model_requirements: ModelRequirements = dataclasses.field(default_factory=ModelRequirements)
    constraints: Tuple[str, ...] = ()
    permissions: Permissions = dataclasses.field(default_factory=Permissions)
    refusal_detector: RefusalDetectorConfig = dataclasses.field(default_factory=RefusalDetectorConfig)
    choice_ttl_s: float = 900.0
    choice_targets: Tuple[ChoiceTargetConfig, ...] = ()
    resources: ResourcePolicy = dataclasses.field(default_factory=ResourcePolicy)

    def __post_init__(self) -> None:
        if self.schema_version != SCHEMA_VERSION or isinstance(self.schema_version, bool):
            raise HarnessError.of(ErrorCode.UNSUPPORTED_SCHEMA,
                                  "HarnessConfig exige schema_version=2; migrar configuração v1")
        try:
            object.__setattr__(self, "cli", CliKind(self.cli))
            object.__setattr__(self, "tier", Tier(self.tier))
            object.__setattr__(self, "validator_mode", ValidatorMode(self.validator_mode))
        except ValueError as exc:
            _fail(str(exc))
        _check_int("max_retries", self.max_retries, 0)
        _check_positive("timeout_s", self.timeout_s)
        if self.total_budget_s is not None:
            _check_positive("total_budget_s", self.total_budget_s)
        if self.max_calls is not None:
            _check_int("max_calls", self.max_calls, 1)
        _check_int("max_output_bytes", self.max_output_bytes, 1)
        if self.max_cost_usd is not None:
            _check_positive("max_cost_usd", self.max_cost_usd, allow_zero=True)
        _check_positive("choice_ttl_s", self.choice_ttl_s)
        if self.validator_mode is ValidatorMode.CUSTOM and not self.validator_id:
            _fail("validator_mode=custom exige validator_id registrado por código confiável")
        if self.validator_id is not None:
            _check_id("validator_id", self.validator_id)
        for name, typ in (("runtime_endpoints", RuntimeEndpoint), ("choice_targets", ChoiceTargetConfig)):
            value = tuple(getattr(self, name))
            if not all(isinstance(v, typ) for v in value):
                _fail(f"{name} contém item inválido")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "constraints", tuple(self.constraints))
        _check_str_tuple("constraints", self.constraints)
        for name, typ in (("model_requirements", ModelRequirements), ("permissions", Permissions),
                          ("refusal_detector", RefusalDetectorConfig), ("resources", ResourcePolicy)):
            if not isinstance(getattr(self, name), typ):
                _fail(f"{name} inválido")
        ids = [e.endpoint_id for e in self.runtime_endpoints]
        if len(ids) != len(set(ids)):
            _fail("endpoint_id duplicado")
        tids = [t.target_id for t in self.choice_targets]
        if len(tids) != len(set(tids)):
            _fail("target_id duplicado")
        for t in self.choice_targets:
            if t.kind == "local_runtime" and t.endpoint_id not in ids:
                _fail(f"destino {t.target_id} referencia endpoint fora da allowlist")
        if self.refusal_detector.endpoint_id is not None and self.refusal_detector.endpoint_id not in ids:
            _fail("refusal_detector.endpoint_id fora da allowlist de runtime_endpoints")

    # --- conveniências -------------------------------------------------
    def endpoint(self, endpoint_id: str) -> RuntimeEndpoint:
        for e in self.runtime_endpoints:
            if e.endpoint_id == endpoint_id:
                return e
        raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"endpoint desconhecido: {endpoint_id}")

    def target(self, target_id: str) -> Optional[ChoiceTargetConfig]:
        return next((t for t in self.choice_targets if t.target_id == target_id), None)

    @property
    def max_local_calls(self) -> int:
        """max_retries conta repetições após a primeira chamada local."""
        return 1 + self.max_retries

    def to_dict(self) -> dict:
        return to_jsonable(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "HarnessConfig":
        if not isinstance(data, Mapping):
            _fail("configuração deve ser objeto JSON")
        check_schema_version(data, what="HarnessConfig")
        return record_from_dict(cls, dict(data), error_code=ErrorCode.INVALID_CONFIG)

    @classmethod
    def from_json(cls, text: str) -> "HarnessConfig":
        try:
            data = json.loads(text)
        except (TypeError, ValueError) as exc:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, f"JSON inválido: {exc}") from None
        return cls.from_dict(data)


__all__ = ["HarnessConfig", "RuntimeEndpoint", "ModelRequirements", "Permissions",
           "RefusalDetectorConfig", "ChoiceTargetConfig", "ResourcePolicy", "is_loopback_url",
           "RUNTIME_KINDS", "TARGET_KINDS"]
