"""Adapter headless do Claude Code CLI (FRT-02).

Flags verificadas no ``--help`` da versão instalada (Claude Code 2.1.x em
2026-12-04) e exigidas antes de executar:

* ``-p/--print`` + ``--output-format json``: modo headless com um objeto JSON
  final (``type=result``, ``is_error``, ``result``, ``stop_reason``,
  ``total_cost_usd``).
* ``--tools ""``: nenhuma ferramenta embutida (permissions.tools=false). Sem
  essa flag o adapter NÃO executa (capability_mismatch): controles não são
  reduzidos para acomodar versões antigas.
* ``--no-session-persistence`` e ``--strict-mcp-config``: usados quando
  disponíveis (sessão descartável, sem MCP de configurações do usuário).

O prompt vai somente por stdin; argv nunca contém dados da tarefa.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from harness.contracts.errors import ErrorCode, ErrorInfo, HarnessError, PolicyDecision
from harness.contracts.protocols import CancelToken, Clock, ProcessRunner, RefusalDetector, SystemClock
from harness.contracts.result import FrontierResponse, ProcessResult, SubtaskContext
from harness.frontier.failures import apply_refusal_assessment, classify_process_failure
from harness.frontier.normalize import normalize

PROVIDER_ID = "claude"
REQUIRED_FLAGS = ("--print", "--output-format")
TOOL_FLAG = "--tools"
OPTIONAL_FLAGS = ("--no-session-persistence", "--strict-mcp-config", "--model")
_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]+)")


@dataclass(frozen=True)
class CliCapabilities:
    version: str
    flags: frozenset

    def missing(self, required: Sequence[str]) -> list:
        return [f for f in required if f not in self.flags]


def parse_help_flags(text: str) -> frozenset:
    return frozenset(_FLAG.findall(text))


class ClaudeCliAdapter:
    """Implementa FrontierAdapter sobre o Claude Code CLI."""

    def __init__(self, runner: ProcessRunner, detector: RefusalDetector, *, executable: str = "claude",
                 cwd: Optional[str] = None, model: Optional[str] = None, max_output_bytes: int = 1_048_576,
                 extra_env: Optional[Mapping[str, str]] = None, clock: Optional[Clock] = None,
                 probe_timeout_s: float = 15.0) -> None:
        self.runner, self.detector = runner, detector
        self.executable, self.cwd, self.model = executable, cwd, model
        self.max_output_bytes = max_output_bytes
        self.extra_env = dict(extra_env or {})
        self.clock = clock or SystemClock()
        self.probe_timeout_s = probe_timeout_s
        self._caps: Optional[CliCapabilities] = None
        self._lock = threading.Lock()

    # -- descoberta de capacidades ---------------------------------------
    def _run(self, argv: Sequence[str], stdin: bytes, deadline: float, cancel: CancelToken,
             limit: Optional[int] = None) -> ProcessResult:
        return self.runner.run(list(argv), stdin=stdin, cwd=self.cwd, env=self.extra_env, deadline=deadline,
                               cancel=cancel, max_output_bytes=limit or self.max_output_bytes)

    def probe(self, *, deadline: float, cancel: CancelToken) -> CliCapabilities:
        with self._lock:
            if self._caps is not None:
                return self._caps
        d = min(deadline, self.clock.monotonic() + self.probe_timeout_s)
        version = self._run([self.executable, "--version"], b"", d, cancel, 65536)
        helptext = self._run([self.executable, "--help"], b"", d, cancel, 262144)
        if version.exit_code != 0 or helptext.exit_code != 0:
            raise HarnessError.of(ErrorCode.SETUP_REQUIRED, "Claude CLI não respondeu a --version/--help")
        caps = CliCapabilities(version.stdout.strip().splitlines()[0][:80] if version.stdout.strip() else "unknown",
                               parse_help_flags(helptext.stdout + "\n" + helptext.stderr))
        with self._lock:
            self._caps = caps
        return caps

    def build_argv(self, caps: CliCapabilities, context: SubtaskContext) -> list:
        argv = [self.executable, "--print", "--output-format", "json"]
        if not context.permits("tools"):
            argv += [TOOL_FLAG, ""]
        for flag in ("--no-session-persistence", "--strict-mcp-config"):
            if flag in caps.flags:
                argv.append(flag)
        if self.model:
            argv += ["--model", self.model]
        return argv

    # -- execução -----------------------------------------------------------
    def run(self, context: SubtaskContext, *, deadline: float, cancel: CancelToken) -> FrontierResponse:
        try:
            caps = self.probe(deadline=deadline, cancel=cancel)
        except HarnessError as exc:
            return self._error(exc.info)
        required = list(REQUIRED_FLAGS) + ([] if context.permits("tools") else [TOOL_FLAG])
        if self.model:
            required.append("--model")
        missing = caps.missing(required)
        if missing:
            return self._error(ErrorInfo.of(ErrorCode.CAPABILITY_MISMATCH,
                                            f"Claude CLI {caps.version} sem flags exigidas: {', '.join(missing)}"))
        try:
            result = self._run(self.build_argv(caps, context), context.render_prompt().encode("utf-8"),
                               deadline, cancel)
        except HarnessError as exc:
            return self._error(exc.info)
        return self.interpret(result, context, deadline=deadline, cancel=cancel, version=caps.version)

    def interpret(self, result: ProcessResult, context: SubtaskContext, *, deadline: float, cancel: CancelToken,
                  version: str = "unknown") -> FrontierResponse:
        meta = {"cli_version": version}
        obj: Optional[Mapping[str, Any]] = None
        if result.stdout.strip() and not result.truncated:
            try:
                parsed = json.loads(result.stdout)
                obj = parsed if isinstance(parsed, dict) else None
            except ValueError:
                obj = None
        cost = obj.get("total_cost_usd") if obj else None
        cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0 else None
        content = obj.get("result") if obj and isinstance(obj.get("result"), str) else None
        transport = classify_process_failure(result) if (result.timed_out or result.cancelled or result.truncated) \
            else None
        if transport is not None:
            return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                             extra_metadata=meta, cost_usd=cost)
        # Recusa estruturada tem precedência sobre erro técnico e independe do exit code.
        if obj is not None and (obj.get("stop_reason") == "refusal" or not obj.get("is_error")):
            assessment = self.detector.assess(context.task, content or "", provider_id=PROVIDER_ID, structured=obj,
                                              deadline=deadline, cancel=cancel)
            if assessment.refusal is not False:
                base = FrontierResponse(None, None, PolicyDecision.CLEAR, None, meta, cost_usd=cost)
                return apply_refusal_assessment(base, assessment, response_text=content)
            if result.exit_code == 0 and not obj.get("is_error"):
                if content is None:
                    return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID,
                                     model=self.model, content="", extra_metadata=meta, cost_usd=cost,
                                     refusal_assessment=assessment)
                return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                                 content=content, extra_metadata=meta, cost_usd=cost, refusal_assessment=assessment)
        if obj is None and result.exit_code == 0:
            return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                             error=ErrorInfo.of(ErrorCode.INVALID_ARTIFACT, "saída JSON do CLI ilegível"),
                             extra_metadata=meta)
        # Erro reportado pelo CLI (is_error ou exit != 0): classificação técnica, nunca política.
        synthetic = ProcessResult(result.stdout[-2000:], result.stderr + "\n" + (content or ""),
                                  result.exit_code if result.exit_code not in (0, None) else 1, result.duration_ms)
        error = classify_process_failure(synthetic)
        return FrontierResponse(None, error, PolicyDecision.CLEAR, None,
                                {**meta, "exit_code": result.exit_code, "duration_ms": result.duration_ms},
                                cost_usd=cost)

    @staticmethod
    def _error(info: ErrorInfo) -> FrontierResponse:
        return FrontierResponse(None, info, PolicyDecision.CLEAR, None, {"provider_id": PROVIDER_ID})


__all__ = ["ClaudeCliAdapter", "CliCapabilities", "parse_help_flags", "PROVIDER_ID", "REQUIRED_FLAGS"]
