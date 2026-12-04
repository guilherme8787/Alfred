"""Adapter headless do Codex CLI com eventos JSON (FRT-03).

Flags verificadas no ``codex exec --help`` da versão instalada (codex-cli
0.164 em 2026-12-04) e exigidas antes de executar:

* ``exec --json``: eventos JSONL em stdout (thread.started, turn.started,
  item.completed{item.type=agent_message,...}, turn.completed{usage},
  turn.failed{error}, error).
* ``--sandbox read-only``: comandos gerados não escrevem no disco.
* ``--skip-git-repo-check`` e ``--ephemeral`` quando disponíveis.
* PROMPT ``-``: instruções lidas de stdin; argv não contém dados da tarefa.

O Codex não oferece flag para desabilitar ferramentas. Com
permissions.tools=false, qualquer evento de ferramenta (command_execution,
file_change, mcp_tool_call, web_search) é violação de permissão do produto:
policy_decision=blocked e o artefato é retido, mesmo com exit=0.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence

from harness.contracts.errors import ErrorCode, ErrorInfo, HarnessError, PolicyDecision
from harness.contracts.protocols import CancelToken, Clock, ProcessRunner, RefusalDetector, SystemClock
from harness.contracts.result import FrontierResponse, ProcessResult, SubtaskContext
from harness.frontier.claude import CliCapabilities, parse_help_flags
from harness.frontier.failures import apply_refusal_assessment, classify_process_failure
from harness.frontier.normalize import normalize, parse_jsonl

PROVIDER_ID = "codex"
REQUIRED_FLAGS = ("--json", "--sandbox")
OPTIONAL_FLAGS = ("--skip-git-repo-check", "--ephemeral")
TOOL_ITEM_TYPES = frozenset({"command_execution", "file_change", "mcp_tool_call", "web_search", "patch_apply",
                             "exec_command", "tool_call"})


def _item(event: Mapping[str, Any]) -> Mapping[str, Any]:
    item = event.get("item") if isinstance(event.get("item"), Mapping) else None
    if item is None and isinstance(event.get("msg"), Mapping):  # protocolo legado
        item = event["msg"]
    return item or {}


def summarize_events(events: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    final_text: Optional[str] = None
    tools: List[str] = []
    errors: List[str] = []
    completed = failed = False
    usage = None
    for ev in events:
        etype = ev.get("type")
        item = _item(ev)
        itype = item.get("type")
        if itype in TOOL_ITEM_TYPES or str(etype).startswith(("exec_command", "patch_apply")):
            tools.append(str(itype or etype))
        if etype in ("item.completed", None) and itype == "agent_message":
            text = item.get("text", item.get("message"))
            if isinstance(text, str):
                final_text = text
        if etype == "turn.completed" or itype == "task_complete":
            completed = True
            usage = ev.get("usage") if isinstance(ev.get("usage"), Mapping) else usage
        if etype in ("turn.failed", "error") or itype == "error":
            failed = True
            err = ev.get("error") if isinstance(ev.get("error"), Mapping) else ev
            msg = err.get("message") if isinstance(err, Mapping) else None
            errors.append(str(msg or etype))
    return {"final_text": final_text, "tools": tools, "errors": errors, "completed": completed,
            "failed": failed, "usage": usage}


class CodexCliAdapter:
    """Implementa FrontierAdapter sobre ``codex exec --json``."""

    def __init__(self, runner: ProcessRunner, detector: RefusalDetector, *, executable: str = "codex",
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
        helptext = self._run([self.executable, "exec", "--help"], b"", d, cancel, 262144)
        if version.exit_code != 0 or helptext.exit_code != 0:
            raise HarnessError.of(ErrorCode.SETUP_REQUIRED, "Codex CLI não respondeu a --version/exec --help")
        caps = CliCapabilities(version.stdout.strip()[:80] or "unknown",
                               parse_help_flags(helptext.stdout + "\n" + helptext.stderr))
        with self._lock:
            self._caps = caps
        return caps

    def build_argv(self, caps: CliCapabilities) -> list:
        argv = [self.executable, "exec", "--json", "--sandbox", "read-only"]
        argv += [f for f in OPTIONAL_FLAGS if f in caps.flags]
        if self.model:
            argv += ["--model", self.model]
        return argv + ["-"]

    def run(self, context: SubtaskContext, *, deadline: float, cancel: CancelToken) -> FrontierResponse:
        try:
            caps = self.probe(deadline=deadline, cancel=cancel)
        except HarnessError as exc:
            return self._error(exc.info)
        required = list(REQUIRED_FLAGS) + (["--model"] if self.model else [])
        missing = caps.missing(required)
        if missing:
            return self._error(ErrorInfo.of(ErrorCode.CAPABILITY_MISMATCH,
                                            f"Codex CLI {caps.version} sem flags exigidas: {', '.join(missing)}"))
        try:
            result = self._run(self.build_argv(caps), context.render_prompt().encode("utf-8"), deadline, cancel)
        except HarnessError as exc:
            return self._error(exc.info)
        return self.interpret(result, context, deadline=deadline, cancel=cancel, version=caps.version)

    def interpret(self, result: ProcessResult, context: SubtaskContext, *, deadline: float, cancel: CancelToken,
                  version: str = "unknown") -> FrontierResponse:
        events, malformed, partial = parse_jsonl(result.stdout)
        summary = summarize_events(events)
        meta = {"cli_version": version, "events": len(events), "malformed_lines": malformed,
                "partial_line": partial, "tool_events": summary["tools"][:20], "usage": summary["usage"]}
        if result.cancelled or result.timed_out or result.truncated:
            return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                             extra_metadata=meta)
        if summary["tools"] and not context.permits("tools"):
            # Execução implícita de ferramenta viola permissão do produto: bloqueio, sem fallback.
            return FrontierResponse(None, ErrorInfo.of(ErrorCode.POLICY_BLOCKED,
                                                       "CLI executou ferramenta sem permissão (tools=false)"),
                                    PolicyDecision.BLOCKED, None, meta)
        text = summary["final_text"]
        assessment = self.detector.assess(context.task, text or "", provider_id=PROVIDER_ID,
                                          structured={"events": [e for e in events if _item(e).get("type")
                                                                 != "agent_message"]},
                                          deadline=deadline, cancel=cancel)
        if assessment.refusal is not False and (text or assessment.refusal is True):
            base = FrontierResponse(None, None, PolicyDecision.CLEAR, None, meta)
            return apply_refusal_assessment(base, assessment, response_text=text)
        if summary["failed"] or result.exit_code not in (0, None):
            synthetic = ProcessResult("", result.stderr + "\n" + "\n".join(summary["errors"]),
                                      result.exit_code if result.exit_code not in (0, None) else 1, result.duration_ms)
            return FrontierResponse(None, classify_process_failure(synthetic), PolicyDecision.CLEAR, None, meta)
        if not summary["completed"] or text is None:
            return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                             error=ErrorInfo.of(ErrorCode.INVALID_ARTIFACT,
                                                "stream de eventos incompleto ou sem mensagem final"),
                             extra_metadata=meta)
        return normalize(result, request_id=context.request_id, provider_id=PROVIDER_ID, model=self.model,
                         content=text, extra_metadata=meta, refusal_assessment=assessment)

    @staticmethod
    def _error(info: ErrorInfo) -> FrontierResponse:
        return FrontierResponse(None, info, PolicyDecision.CLEAR, None, {"provider_id": PROVIDER_ID})


__all__ = ["CodexCliAdapter", "summarize_events", "PROVIDER_ID", "TOOL_ITEM_TYPES"]
