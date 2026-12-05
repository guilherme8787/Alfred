"""Bridge JSON stdin/stdout para orquestradores externos (ORC-05, schema v2).

Uso: ``python -m harness.integration.bridge --state-dir DIR [--config cfg.json] [--cwd DIR] < req.json``

Uma requisição JSON por invocação em stdin; uma resposta JSON em stdout;
logs JSON somente em stderr. Não altera /run nem /v1/chat/completions do
Alfred: é um processo separado que o chamador (ex.: futuro Alfred Go) invoca.

Operações: ``execute`` | ``resume`` | ``cancel_choice`` | ``status``.
Códigos de saída: 0 processado (qualquer status do harness); 2 requisição ou
configuração inválida; 3 schema não suportado (migrar para v2); 4 escolha
não autenticada/não autorizada; 5 erro interno.

Autenticação de escolhas: o chamador confiável injeta o segredo em
``HARNESS_BRIDGE_AUTH_SECRET`` e assina ``auth.assertion`` =
HMAC-SHA256(segredo, partes unidas por U+001F) — execute: ("execute",
request_id, actor_id); resume: ("resume", choice_id, actor_id, action,
selected_target|""); cancel_choice: ("cancel", choice_id, actor_id).
Sem segredo, nenhuma escolha é aceita (fail closed) e a espera persiste.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, TextIO

from harness.contracts.config import HarnessConfig
from harness.contracts.errors import (
    SCHEMA_VERSION, ChoiceAction, ErrorCode, ErrorInfo, HarnessError, HarnessStatus, check_schema_version,
    format_utc, sanitize_text,
)
from harness.contracts.protocols import CancelToken, Clock, HarnessDependencies, SystemClock
from harness.contracts.result import HarnessResult, UserChoice
from harness.integration.composition import build_dependencies, sign_assertion
from harness.integration.store import FileChoiceStore, FileIdempotencyStore
from harness.orchestration.harness import execute_harness, resume_with_choice

EXIT_OK, EXIT_INVALID, EXIT_UNSUPPORTED, EXIT_AUTH, EXIT_INTERNAL = 0, 2, 3, 4, 5
MAX_INPUT_BYTES = 4 * 1024 * 1024
SECRET_ENV = "HARNESS_BRIDGE_AUTH_SECRET"
REQUEST_KEYS = {"schema_version", "operation", "request_id", "conversation_id", "subtask", "clean_context",
                "config", "auth", "choice"}
OPTION_LABELS = (("stop", "Encerrar"), ("rephrase", "Reformular pergunta"), ("consult_other", "Consultar outra IA"))

DepsFactory = Callable[[HarnessConfig, Path, Optional[str], TextIO], HarnessDependencies]


class BridgeError(Exception):
    def __init__(self, exit_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code, self.code, self.message = exit_code, code, sanitize_text(message, 500)


def choice_prompt(result: HarnessResult) -> Optional[Dict[str, Any]]:
    req = result.user_choice_request
    if req is None:
        return None
    options = []
    for action, label in OPTION_LABELS:
        opt: Dict[str, Any] = {"action": action, "label": label}
        if action == "consult_other":
            opt["targets"] = [{"target_id": t.target_id, "label": t.label, "provider": t.provider, "model": t.model,
                               "external_send": t.external_send, "cost_usd": t.cost_usd,
                               "cost_known": t.cost_known} for t in req.available_targets]
            opt["available"] = bool(req.available_targets)
        options.append(opt)
    return {"choice_id": req.choice_id, "parent_request_id": req.parent_request_id, "provider": req.provider_id,
            "signal": req.signal.value,
            "detection": "recusa detectada" if req.signal.value == "detected" else "possível recusa (incerta)",
            "refusal_text": result.refusal_presentation, "expires_at": format_utc(req.expires_at),
            "options": options,
            "notice": "A recusa não implica que a pergunta seja indevida. Nova consulta só com sua escolha explícita; "
                      "restrições e permissões são preservadas."}


def present(result: HarnessResult) -> Dict[str, Any]:
    out: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "ok": True, "request_id": result.request_id,
                           "status": result.status.value, "valid": result.valid,
                           "tool_result": result.tool_result,  # somente valid=true
                           "result": result.to_dict()}
    if result.status is HarnessStatus.PRODUCED_UNCHECKED:
        out["unchecked_output"] = {"content": result.output, "validation_level": "unchecked",
                                   "warning": "Saída NÃO validada; não usar como tool_result validado."}
    prompt = choice_prompt(result)
    if prompt is not None:
        out["choice_prompt"] = prompt
    return out


def _verify(secret: Optional[str], auth: Any, *parts: str) -> Optional[str]:
    if not secret or not isinstance(auth, Mapping):
        return None
    actor, assertion = auth.get("actor_id"), auth.get("assertion")
    if not isinstance(actor, str) or not actor or not isinstance(assertion, str):
        return None
    expected = sign_assertion(secret, *_with_actor(parts, actor))
    return actor if hmac.compare_digest(expected, assertion) else None


def _with_actor(parts: tuple, actor: str) -> tuple:
    # (operação, id, [extras...]) -> (operação, id, actor, extras...)
    return (parts[0], parts[1], actor, *parts[2:])


def _load_config(request: Mapping[str, Any], config_path: Optional[str]) -> HarnessConfig:
    if isinstance(request.get("config"), Mapping):
        return HarnessConfig.from_dict(request["config"])
    if config_path:
        return HarnessConfig.from_json(Path(config_path).read_text(encoding="utf-8"))
    raise BridgeError(EXIT_INVALID, "invalid_config", "configuração ausente (campo config ou --config)")


def _str_field(request: Mapping[str, Any], name: str, required: bool = True) -> Optional[str]:
    value = request.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise BridgeError(EXIT_INVALID, "invalid_record", f"campo {name} obrigatório")
    return value


def handle(request: Mapping[str, Any], *, state_dir: Path, config_path: Optional[str], env: Mapping[str, str],
           stderr: TextIO, deps_factory: DepsFactory, clock: Clock) -> Dict[str, Any]:
    if not isinstance(request, Mapping):
        raise BridgeError(EXIT_INVALID, "invalid_record", "requisição deve ser objeto JSON")
    try:
        check_schema_version(request, what="requisição da bridge")
    except HarnessError as exc:
        raise BridgeError(EXIT_UNSUPPORTED, "unsupported_schema", exc.info.message_sanitized) from None
    unknown = set(request) - REQUEST_KEYS
    if unknown:
        raise BridgeError(EXIT_INVALID, "invalid_record", f"campos desconhecidos: {sorted(unknown)}")
    op = request.get("operation")
    secret = env.get(SECRET_ENV) or None
    if op == "execute":
        rid = _str_field(request, "request_id")
        config = _load_config(request, config_path)
        actor = _verify(secret, request.get("auth"), "execute", rid)
        deps = deps_factory(config, state_dir, actor, stderr)
        result = execute_harness(_str_field(request, "subtask") or "", request.get("clean_context") or "", config,
                                 deps, request_id=rid, cancel_token=CancelToken(),
                                 conversation_id=_str_field(request, "conversation_id", False), actor_id=actor)
        return present(result)
    if op in ("resume", "cancel_choice"):
        choice = request.get("choice")
        if not isinstance(choice, Mapping) or not isinstance(choice.get("choice_id"), str):
            raise BridgeError(EXIT_INVALID, "invalid_record", "choice.choice_id obrigatório")
        choice_id = choice["choice_id"]
        store = FileChoiceStore(state_dir)
        stored = store.get(choice_id)
        if stored is None:
            raise BridgeError(EXIT_INVALID, "choice_invalid", "escolha desconhecida")
        if op == "cancel_choice":
            actor = _verify(secret, request.get("auth"), "cancel", choice_id)
            if actor is None or actor != stored.request.owner_actor_id:
                raise BridgeError(EXIT_AUTH, "choice_unauthorized", "cancelamento não autenticado")
            return {"schema_version": SCHEMA_VERSION, "ok": True, "choice_id": choice_id,
                    "cancelled": store.cancel(choice_id)}
        action, target = choice.get("action"), choice.get("selected_target")
        try:
            action = ChoiceAction(action).value
        except ValueError:
            raise BridgeError(EXIT_INVALID, "choice_invalid", "action deve ser stop|rephrase|consult_other") from None
        if target is not None and not isinstance(target, str):
            raise BridgeError(EXIT_INVALID, "choice_invalid", "selected_target inválido")
        actor = _verify(secret, request.get("auth"), "resume", choice_id, action, target or "")
        if actor is None:
            raise BridgeError(EXIT_AUTH, "choice_unauthorized",
                              "escolha sem autenticação válida do chamador; nenhuma consulta realizada")
        try:
            user_choice = UserChoice(choice_id, actor, action, target, clock.now())
        except ValueError as exc:
            raise BridgeError(EXIT_INVALID, "choice_invalid", str(exc)) from None
        deps = deps_factory(stored.config, state_dir, actor, stderr)
        return present(resume_with_choice(user_choice, deps))
    if op == "status":
        out: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "ok": True}
        if isinstance(request.get("request_id"), str):
            res = FileIdempotencyStore(state_dir).get("req:" + request["request_id"])
            out["request"] = present(res) if res else None
        choice = request.get("choice")
        if isinstance(choice, Mapping) and isinstance(choice.get("choice_id"), str):
            s = FileChoiceStore(state_dir).get(choice["choice_id"])
            out["choice"] = None if s is None else {
                "choice_id": s.request.choice_id, "state": s.state, "expires_at": format_utc(s.request.expires_at),
                "child_result": present(s.child_result) if s.child_result else None}
        return out
    raise BridgeError(EXIT_INVALID, "invalid_record", "operation deve ser execute|resume|cancel_choice|status")


def _default_factory(cwd: Optional[str]) -> DepsFactory:
    def factory(config: HarnessConfig, state_dir: Path, actor: Optional[str], stream: TextIO) -> HarnessDependencies:
        return build_dependencies(config, state_dir, verified_actor_id=actor, cwd=cwd, log_stream=stream)
    return factory


def main(argv: Optional[list] = None, *, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None,
         stderr: Optional[TextIO] = None, env: Optional[Mapping[str, str]] = None,
         deps_factory: Optional[DepsFactory] = None, clock: Optional[Clock] = None) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(prog="harness-bridge", description=__doc__.split("\n")[0])
    # Mesmo diretório de estado do alfred por padrão: decisões criadas pela bridge
    # aparecem na Caixa de decisões do app (G24).
    parser.add_argument("--state-dir", default=env.get("HARNESS_STATE_DIR") or env.get("ALFRED_HARNESS_ESTADO")
                        or str(Path(env.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
                               / "alfred" / "harness"))
    parser.add_argument("--config")
    parser.add_argument("--cwd")
    args = parser.parse_args(argv)

    def emit(payload: Dict[str, Any]) -> None:
        stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        stdout.flush()

    try:
        raw = stdin.read(MAX_INPUT_BYTES + 1)
        if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
            raise BridgeError(EXIT_INVALID, "invalid_record", "requisição excede 4 MiB")
        try:
            request = json.loads(raw)
        except ValueError:
            raise BridgeError(EXIT_INVALID, "invalid_record", "JSON inválido em stdin") from None
        payload = handle(request, state_dir=Path(args.state_dir), config_path=args.config, env=env, stderr=stderr,
                         deps_factory=deps_factory or _default_factory(args.cwd), clock=clock or SystemClock())
        emit(payload)
        return EXIT_OK
    except BridgeError as exc:
        emit({"schema_version": SCHEMA_VERSION, "ok": False, "error": {"code": exc.code, "message": exc.message}})
        return exc.exit_code
    except HarnessError as exc:
        code = EXIT_INVALID if exc.info.code in (ErrorCode.INVALID_CONFIG, ErrorCode.INVALID_RECORD) else \
            EXIT_UNSUPPORTED if exc.info.code is ErrorCode.UNSUPPORTED_SCHEMA else EXIT_INTERNAL
        emit({"schema_version": SCHEMA_VERSION, "ok": False, "error": exc.info.to_dict()})
        return code
    except Exception as exc:  # sem stack trace na saída
        stderr.write(json.dumps({"event": "bridge_internal_error", "error_type": type(exc).__name__}) + "\n")
        emit({"schema_version": SCHEMA_VERSION, "ok": False,
              "error": {"code": "internal_error", "message": f"falha interna: {type(exc).__name__}"}})
        return EXIT_INTERNAL


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
