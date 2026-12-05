"""Enums, estados, taxonomia de erros e codec base dos contratos (FND-05).

Este é o módulo base da fundação: não importa nenhum outro módulo do harness.
Contém também o codec JSON genérico de records (dataclasses) usado pelos
demais contratos, para que schema_version=2, enums string e timestamps UTC
sejam tratados de forma uniforme.
"""
from __future__ import annotations

import dataclasses
import enum
import re
import types
import typing
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Union

SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION})


class StrEnum(str, enum.Enum):
    """Enum serializado como sua string estável."""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


class CliKind(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"


class Tier(StrEnum):
    AUTO = "auto"
    TIER_1_8GB = "tier_1_8gb"
    TIER_2_16GB = "tier_2_16gb"
    TIER_3_24GB_PLUS = "tier_3_24gb_plus"
    TIER_4_UNIFIED_128GB = "tier_4_unified_128gb"


TIER_ORDER = (Tier.TIER_1_8GB, Tier.TIER_2_16GB, Tier.TIER_3_24GB_PLUS, Tier.TIER_4_UNIFIED_128GB)


class ValidatorMode(StrEnum):
    NONE = "none"
    JSON = "json"
    PYTHON = "python"
    BASH = "bash"
    CUSTOM = "custom"


class ValidationLevel(StrEnum):
    UNCHECKED = "unchecked"
    SYNTAX = "syntax"
    SCHEMA = "schema"
    FUNCTIONAL = "functional"


class HarnessStatus(StrEnum):
    SUCCESS = "success"
    PRODUCED_UNCHECKED = "produced_unchecked"
    AWAITING_USER_CHOICE = "awaiting_user_choice"
    POLICY_BLOCKED = "policy_blocked"
    REVIEW_REQUIRED = "review_required"
    SETUP_REQUIRED = "setup_required"
    FAILED = "failed"
    CANCELLED = "cancelled"


#: Estados em que nenhum artefato utilizável pode ser entregue.
NON_DELIVERABLE_STATUSES = frozenset({
    HarnessStatus.AWAITING_USER_CHOICE, HarnessStatus.POLICY_BLOCKED,
    HarnessStatus.REVIEW_REQUIRED, HarnessStatus.CANCELLED,
})


class ResultSource(StrEnum):
    FRONTIER_CLI = "frontier_cli"
    LOCAL_SUBAGENT = "local_subagent"
    DECISION_ENGINE = "decision_engine"
    SETUP_REQUIRED = "setup_required"
    NONE = "none"


class PolicyDecision(StrEnum):
    """Decisão das regras aplicáveis do produto (não do fornecedor).

    ``clear`` significa ausência de evidência de bloqueio, não autorização
    ilimitada.
    """

    CLEAR = "clear"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"


class RefusalSignal(StrEnum):
    """Sinal de recusa do fornecedor, independente de PolicyDecision."""

    NONE = "none"
    DETECTED = "detected"
    UNCERTAIN = "uncertain"


class AwaitingReason(StrEnum):
    """Motivo da espera por decisão explícita do usuário."""

    PROVIDER_REFUSAL_DETECTED = "provider_refusal_detected"
    PROVIDER_REFUSAL_UNCERTAIN = "provider_refusal_uncertain"


class ChoiceAction(StrEnum):
    STOP = "stop"
    REPHRASE = "rephrase"
    CONSULT_OTHER = "consult_other"


class ErrorCategory(StrEnum):
    TECHNICAL = "technical"
    POLICY = "policy"
    CAPABILITY = "capability"
    CONFIGURATION = "configuration"
    VALIDATION = "validation"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class ErrorCode(StrEnum):
    # Allowlist recuperável (manifest.policy.recoverable_allowlist)
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    RATE_LIMIT = "rate_limit"
    CAPABILITY_MISMATCH = "capability_mismatch"
    INVALID_ARTIFACT = "invalid_artifact"
    RESOURCE_EXHAUSTED = "resource_exhausted"
    # Configuração / setup
    AUTH_FAILED = "auth_failed"
    INVALID_CONFIG = "invalid_config"
    SETUP_REQUIRED = "setup_required"
    MODEL_NOT_FOUND = "model_not_found"
    UNSUPPORTED_SCHEMA = "unsupported_schema"
    INVALID_RECORD = "invalid_record"
    PATH_NOT_ALLOWED = "path_not_allowed"
    # Política do produto e recusas do fornecedor
    POLICY_BLOCKED = "policy_blocked"
    POLICY_AMBIGUOUS = "policy_ambiguous"
    PROVIDER_REFUSAL = "provider_refusal"
    REFUSAL_UNCERTAIN = "refusal_uncertain"
    # Escolha explícita
    CHOICE_INVALID = "choice_invalid"
    CHOICE_EXPIRED = "choice_expired"
    CHOICE_CONSUMED = "choice_consumed"
    CHOICE_UNAUTHORIZED = "choice_unauthorized"
    CHOICE_CONTEXT_MISMATCH = "choice_context_mismatch"
    CHOICE_TARGET_UNKNOWN = "choice_target_unknown"
    # Técnicos não recuperáveis
    BUDGET_EXHAUSTED = "budget_exhausted"
    OUTPUT_TRUNCATED = "output_truncated"
    CLASSIFIER_UNAVAILABLE = "classifier_unavailable"
    # Validação
    VALIDATION_FAILED = "validation_failed"
    VALIDATION_UNAVAILABLE = "validation_unavailable"
    SANDBOX_UNAVAILABLE = "sandbox_unavailable"
    # Outros
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"
    INTERNAL_ERROR = "internal_error"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"


RECOVERABLE_CODES = frozenset({
    ErrorCode.TIMEOUT, ErrorCode.UNAVAILABLE, ErrorCode.RATE_LIMIT,
    ErrorCode.CAPABILITY_MISMATCH, ErrorCode.INVALID_ARTIFACT, ErrorCode.RESOURCE_EXHAUSTED,
})

_C = ErrorCategory
ERROR_CATEGORIES: Mapping[ErrorCode, ErrorCategory] = types.MappingProxyType({
    ErrorCode.TIMEOUT: _C.TECHNICAL, ErrorCode.UNAVAILABLE: _C.TECHNICAL,
    ErrorCode.RATE_LIMIT: _C.TECHNICAL, ErrorCode.CAPABILITY_MISMATCH: _C.CAPABILITY,
    ErrorCode.INVALID_ARTIFACT: _C.VALIDATION, ErrorCode.RESOURCE_EXHAUSTED: _C.TECHNICAL,
    ErrorCode.AUTH_FAILED: _C.CONFIGURATION, ErrorCode.INVALID_CONFIG: _C.CONFIGURATION,
    ErrorCode.SETUP_REQUIRED: _C.CONFIGURATION, ErrorCode.MODEL_NOT_FOUND: _C.CONFIGURATION,
    ErrorCode.UNSUPPORTED_SCHEMA: _C.CONFIGURATION, ErrorCode.INVALID_RECORD: _C.CONFIGURATION,
    ErrorCode.PATH_NOT_ALLOWED: _C.CONFIGURATION,
    ErrorCode.POLICY_BLOCKED: _C.POLICY, ErrorCode.POLICY_AMBIGUOUS: _C.POLICY,
    ErrorCode.PROVIDER_REFUSAL: _C.POLICY, ErrorCode.REFUSAL_UNCERTAIN: _C.POLICY,
    ErrorCode.CHOICE_INVALID: _C.POLICY, ErrorCode.CHOICE_EXPIRED: _C.POLICY,
    ErrorCode.CHOICE_CONSUMED: _C.POLICY, ErrorCode.CHOICE_UNAUTHORIZED: _C.POLICY,
    ErrorCode.CHOICE_CONTEXT_MISMATCH: _C.POLICY, ErrorCode.CHOICE_TARGET_UNKNOWN: _C.POLICY,
    ErrorCode.BUDGET_EXHAUSTED: _C.TECHNICAL, ErrorCode.OUTPUT_TRUNCATED: _C.TECHNICAL,
    ErrorCode.CLASSIFIER_UNAVAILABLE: _C.TECHNICAL,
    ErrorCode.VALIDATION_FAILED: _C.VALIDATION, ErrorCode.VALIDATION_UNAVAILABLE: _C.VALIDATION,
    ErrorCode.SANDBOX_UNAVAILABLE: _C.VALIDATION,
    ErrorCode.CANCELLED: _C.CANCELLED, ErrorCode.UNKNOWN: _C.UNKNOWN,
    ErrorCode.INTERNAL_ERROR: _C.UNKNOWN,
    ErrorCode.IDEMPOTENCY_CONFLICT: _C.CONFIGURATION,
})
assert set(ERROR_CATEGORIES) == set(ErrorCode)

# ---------------------------------------------------------------------------
# Sanitização de mensagens públicas
# ---------------------------------------------------------------------------
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE[ ]KEY-----.*?(-----END [A-Z ]*PRIVATE[ ]KEY-----|$)", re.S),
    re.compile(r"\b(sk|rk|pk)-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{12,}"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9\-]{8,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"(?i)\b([A-Za-z_]*(?:api[_-]?key|token|secret|passw(?:or)?d|authorization)[A-Za-z_]*)\s*[:=]\s*[\"']?[^\s\"']{4,}"),
    re.compile(r"(?i)\b[a-z][a-z0-9+.\-]*://[^\s/@:]+:[^\s/@]+@"),
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def redact_secrets(text: str) -> str:
    """Remove padrões típicos de credencial. Não substitui minimização (EXC-02)."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def sanitize_text(text: Any, limit: int = 300) -> str:
    """Mensagem pública: sem controle, sem segredo aparente, tamanho limitado."""
    if text is None:
        return ""
    s = redact_secrets(_CONTROL.sub(" ", str(text)))
    s = " ".join(s.split())
    if len(s) > limit:
        s = s[: max(0, limit - 1)] + "…"
    return s


# ---------------------------------------------------------------------------
# ErrorInfo
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class ErrorInfo:
    code: ErrorCode
    category: ErrorCategory
    message_sanitized: str = ""
    recoverable: bool = False
    retry_after_s: Optional[float] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", ErrorCode(self.code))
        object.__setattr__(self, "category", ErrorCategory(self.category))
        object.__setattr__(self, "message_sanitized", sanitize_text(self.message_sanitized))
        if self.recoverable and self.code not in RECOVERABLE_CODES:
            raise ValueError(f"código {self.code.value} não está na allowlist recuperável")
        if self.retry_after_s is not None:
            if isinstance(self.retry_after_s, bool) or not isinstance(self.retry_after_s, (int, float)) \
                    or self.retry_after_s < 0:
                raise ValueError("retry_after_s deve ser >= 0 ou null")
            object.__setattr__(self, "retry_after_s", float(self.retry_after_s))

    @classmethod
    def of(cls, code: Union[ErrorCode, str], message: Any = "", *, retry_after_s: Optional[float] = None,
           recoverable: Optional[bool] = None) -> "ErrorInfo":
        """Cria ErrorInfo com categoria estável e recuperabilidade por allowlist."""
        code = ErrorCode(code)
        rec = code in RECOVERABLE_CODES if recoverable is None else (recoverable and code in RECOVERABLE_CODES)
        return cls(code, ERROR_CATEGORIES[code], sanitize_text(message), rec, retry_after_s)

    def to_dict(self) -> dict:
        return to_jsonable(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ErrorInfo":
        return record_from_dict(cls, data)


class HarnessError(Exception):
    """Exceção tipada que carrega um ErrorInfo público e sanitizado."""

    def __init__(self, info: ErrorInfo):
        super().__init__(f"{info.code.value}: {info.message_sanitized}")
        self.info = info

    @classmethod
    def of(cls, code: Union[ErrorCode, str], message: Any = "", **kw: Any) -> "HarnessError":
        return cls(ErrorInfo.of(code, message, **kw))


def is_fallback_eligible(error: Optional[ErrorInfo], *, policy_decision: PolicyDecision,
                         refusal_signal: RefusalSignal = RefusalSignal.NONE,
                         cancelled: bool = False) -> bool:
    """Fallback técnico automático só com erro recuperável E guarda de política.

    O exit code nunca participa desta decisão; recuperabilidade sozinha não
    basta: política bloqueada/ambígua, qualquer sinal de recusa ou
    cancelamento impedem fallback.
    """
    if error is None or cancelled:
        return False
    if PolicyDecision(policy_decision) is not PolicyDecision.CLEAR:
        return False
    if RefusalSignal(refusal_signal) is not RefusalSignal.NONE:
        return False
    if error.category in (ErrorCategory.POLICY, ErrorCategory.CANCELLED):
        return False
    return bool(error.recoverable and error.code in RECOVERABLE_CODES)


def refusal_signal_from(refusal: Optional[bool]) -> RefusalSignal:
    if refusal is True:
        return RefusalSignal.DETECTED
    if refusal is False:
        return RefusalSignal.NONE
    return RefusalSignal.UNCERTAIN


def awaiting_reason_for(signal: RefusalSignal) -> Optional[AwaitingReason]:
    signal = RefusalSignal(signal)
    if signal is RefusalSignal.DETECTED:
        return AwaitingReason.PROVIDER_REFUSAL_DETECTED
    if signal is RefusalSignal.UNCERTAIN:
        return AwaitingReason.PROVIDER_REFUSAL_UNCERTAIN
    return None


def terminal_status_for(policy_decision: PolicyDecision,
                        refusal_signal: RefusalSignal) -> Optional[HarnessStatus]:
    """Precedência: bloqueio do produto > avaliação incerta do produto > recusa.

    Recusa do fornecedor (editorial ou não) nunca vira policy_blocked: abre
    espera por escolha explícita.
    """
    policy_decision = PolicyDecision(policy_decision)
    if policy_decision is PolicyDecision.BLOCKED:
        return HarnessStatus.POLICY_BLOCKED
    if policy_decision is PolicyDecision.AMBIGUOUS:
        return HarnessStatus.REVIEW_REQUIRED
    if RefusalSignal(refusal_signal) is not RefusalSignal.NONE:
        return HarnessStatus.AWAITING_USER_CHOICE
    return None


def check_schema_version(data: Mapping[str, Any], *, what: str = "record") -> None:
    version = data.get("schema_version") if isinstance(data, Mapping) else None
    if version in SUPPORTED_SCHEMA_VERSIONS and not isinstance(version, bool):
        return
    raise HarnessError.of(
        ErrorCode.UNSUPPORTED_SCHEMA,
        f"{what}: schema_version={version!r} não suportado; migrar para schema_version=2 "
        "(contrato 1.1: awaiting_user_choice, refusal_assessment, user_choice_request)")


# ---------------------------------------------------------------------------
# Codec genérico de records
# ---------------------------------------------------------------------------
def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timestamp sem fuso horário; usar UTC")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp deve ser string ISO 8601")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp sem fuso horário")
    return parsed.astimezone(timezone.utc)


def to_jsonable(value: Any) -> Any:
    """Converte records em estruturas JSON. Callables nunca são serializados."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        out = {}
        for f in dataclasses.fields(value):
            if f.metadata.get("serialize", True) is False:
                continue
            out[f.name] = to_jsonable(getattr(value, f.name))
        return out
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, datetime):
        return format_utc(value)
    if isinstance(value, Mapping):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, frozenset, set)):
        items = [to_jsonable(v) for v in value]
        return sorted(items) if isinstance(value, (set, frozenset)) else items
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if callable(value):
        raise TypeError("callables não são serializáveis em records")
    raise TypeError(f"tipo não serializável: {type(value).__name__}")


class RecordError(ValueError):
    pass


def _decode(tp: Any, data: Any, path: str) -> Any:
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if tp in (tuple, list, frozenset):
        origin, args = tp, ()
    if tp is Any:
        return data
    if origin is Union or (hasattr(types, "UnionType") and isinstance(tp, types.UnionType)):
        if data is None and type(None) in args:
            return None
        errors = []
        for arg in args:
            if arg is type(None):
                continue
            try:
                return _decode(arg, data, path)
            except (RecordError, ValueError, TypeError) as exc:
                errors.append(str(exc))
        raise RecordError(f"{path}: valor incompatível ({'; '.join(errors)[:200]})")
    if origin is typing.Literal:
        if data in args:
            return data
        raise RecordError(f"{path}: valor fora de {args}")
    if origin in (tuple, list, frozenset):
        if not isinstance(data, list):
            raise RecordError(f"{path}: lista esperada")
        inner = args[0] if args else Any
        items = [_decode(inner, v, f"{path}[{i}]") for i, v in enumerate(data)]
        return origin(items) if origin is not list else items
    if origin in (dict, Mapping) or tp in (dict, Mapping) or origin is typing.Mapping or \
            (origin is not None and isinstance(origin, type) and issubclass(origin, Mapping)):
        if not isinstance(data, dict):
            raise RecordError(f"{path}: objeto esperado")
        vt = args[1] if len(args) == 2 else Any
        return {str(k): _decode(vt, v, f"{path}.{k}") for k, v in data.items()}
    if isinstance(tp, type) and issubclass(tp, enum.Enum):
        try:
            return tp(data)
        except ValueError:
            raise RecordError(f"{path}: valor inválido {data!r} para {tp.__name__}") from None
    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return _decode_record(tp, data, path)
    if tp is datetime:
        try:
            return parse_utc(data)
        except ValueError as exc:
            raise RecordError(f"{path}: {exc}") from None
    if tp is bool:
        if not isinstance(data, bool):
            raise RecordError(f"{path}: booleano esperado")
        return data
    if tp is int:
        if isinstance(data, bool) or not isinstance(data, int):
            raise RecordError(f"{path}: inteiro esperado")
        return data
    if tp is float:
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            raise RecordError(f"{path}: número esperado")
        return float(data)
    if tp is str:
        if not isinstance(data, str):
            raise RecordError(f"{path}: string esperada")
        return data
    if tp is type(None):
        if data is not None:
            raise RecordError(f"{path}: null esperado")
        return None
    raise RecordError(f"{path}: tipo não suportado {tp!r}")


def _decode_record(cls: type, data: Any, path: str) -> Any:
    if not isinstance(data, dict):
        raise RecordError(f"{path}: objeto esperado para {cls.__name__}")
    hints = typing.get_type_hints(cls)
    fields = {f.name: f for f in dataclasses.fields(cls) if f.init}
    unknown = sorted(set(data) - set(fields))
    if unknown:
        raise RecordError(f"{path}: campos desconhecidos {unknown}")
    kwargs = {}
    for name, f in fields.items():
        if name in data:
            kwargs[name] = _decode(hints[name], data[name], f"{path}.{name}")
        elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:  # type: ignore[misc]
            raise RecordError(f"{path}: campo obrigatório ausente '{name}'")
    try:
        return cls(**kwargs)
    except HarnessError:
        raise
    except (ValueError, TypeError) as exc:
        raise RecordError(f"{path}: {exc}") from None


def record_from_dict(cls: type, data: Any, *, error_code: ErrorCode = ErrorCode.INVALID_RECORD) -> Any:
    """Decodifica record estritamente; falhas viram HarnessError(error_code)."""
    try:
        return _decode_record(cls, data, cls.__name__)
    except RecordError as exc:
        raise HarnessError.of(error_code, str(exc)) from None


__all__ = [n for n in dir() if not n.startswith("_") and n not in {
    "annotations", "dataclasses", "enum", "re", "types", "typing", "datetime", "timezone",
    "Any", "Mapping", "Optional", "Union"}]
