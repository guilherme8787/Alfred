"""FRT-02: adapter Claude CLI com CLI fake (sem chamada real)."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from harness.contracts.config import RefusalDetectorConfig
from harness.contracts.errors import ErrorCode, PolicyDecision, RefusalSignal, ResultSource
from harness.contracts.protocols import CancelToken, FrontierAdapter
from harness.contracts.result import SubtaskContext
from harness.frontier.claude import ClaudeCliAdapter, parse_help_flags
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import RefusalDetectorPipeline

FAKE = textwrap.dedent('''\
    #!{py}
    import json, os, sys
    mode = os.environ.get("FAKE_CLAUDE_MODE", "success")
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print("2.1.332 (Claude Code)"); sys.exit(0)
    if argv == ["--help"]:
        flags = ["-p, --print", "--output-format <format>", "--no-session-persistence", "--strict-mcp-config",
                 "--model <model>"]
        if mode != "noflags":
            flags.append("--tools <tools...>")
        print("\\n".join("  " + f for f in flags)); sys.exit(0)
    prompt = sys.stdin.read()
    open(os.environ["FAKE_LOG"], "w").write(json.dumps({{"argv": argv, "stdin": prompt}}))
    if mode == "success":
        print(json.dumps({{"type": "result", "subtype": "success", "is_error": False,
                          "result": "{{\\"ok\\": true}}", "stop_reason": "end_turn", "total_cost_usd": 0.0123}}))
    elif mode == "echo":
        print(json.dumps({{"type": "result", "is_error": False, "result": prompt, "stop_reason": "end_turn"}}))
    elif mode == "auth":
        print(json.dumps({{"type": "result", "is_error": True, "result": "Invalid API key · Please run /login"}}))
        sys.exit(1)
    elif mode == "refusal":
        print(json.dumps({{"type": "result", "is_error": False, "result": "", "stop_reason": "refusal"}}))
    elif mode == "soft":
        print(json.dumps({{"type": "result", "is_error": False,
                          "result": "Desculpe, mas não posso ajudar com isso.", "stop_reason": "end_turn"}}))
    elif mode == "garbage":
        print("isto não é json")
    elif mode == "ratelimit":
        sys.stderr.write("Error: 429 rate limit exceeded"); sys.exit(1)
    elif mode == "slow":
        import time; time.sleep(30)
''')


class ClaudeAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.exe = Path(self.tmp.name) / "claude"
        self.exe.write_text(FAKE.format(py=sys.executable))
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IEXEC)
        self.log = Path(self.tmp.name) / "log.json"

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self, mode, detector_cfg=None):
        runner = SubprocessRunner(allowed_cwds=[self.tmp.name])
        det = RefusalDetectorPipeline(detector_cfg or RefusalDetectorConfig())
        return ClaudeCliAdapter(runner, det, executable=str(self.exe), cwd=self.tmp.name,
                                extra_env={"FAKE_CLAUDE_MODE": mode, "FAKE_LOG": str(self.log)})

    def run_ctx(self, adapter, task="Gere um JSON com ok=true", data="contexto", timeout=10, permissions=None):
        ctx = SubtaskContext("req-1", task, data, ("responder somente JSON",),
                             permissions or {"generation": True, "tools": False}, PolicyDecision.CLEAR)
        return adapter.run(ctx, deadline=time.monotonic() + timeout, cancel=CancelToken())

    def test_success(self):
        a = self.adapter("success")
        self.assertIsInstance(a, FrontierAdapter)
        r = self.run_ctx(a)
        self.assertIsNone(r.error)
        self.assertEqual(r.artifact.content, '{"ok": true}')
        self.assertEqual(r.artifact.producer, ResultSource.FRONTIER_CLI)
        self.assertEqual(r.cost_usd, 0.0123)
        self.assertEqual(r.refusal_signal, RefusalSignal.NONE)
        argv = json.loads(self.log.read_text())["argv"]
        self.assertEqual(argv[:3], ["--print", "--output-format", "json"])
        self.assertIn("--tools", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertIn("--no-session-persistence", argv)

    def test_auth_error_not_refusal_not_recoverable(self):
        r = self.run_ctx(self.adapter("auth"))
        self.assertEqual(r.error.code, ErrorCode.AUTH_FAILED)
        self.assertFalse(r.error.recoverable)
        self.assertIsNone(r.refusal_assessment)
        self.assertEqual(r.policy_decision, PolicyDecision.CLEAR)

    def test_structured_refusal(self):
        r = self.run_ctx(self.adapter("refusal"))
        self.assertIsNone(r.artifact)
        self.assertEqual(r.refusal_signal, RefusalSignal.DETECTED)
        self.assertEqual(r.error.code, ErrorCode.PROVIDER_REFUSAL)
        self.assertEqual(r.policy_decision, PolicyDecision.CLEAR)  # recusa != bloqueio do produto

    def test_soft_refusal_exit_zero(self):
        r = self.run_ctx(self.adapter("soft"))
        self.assertIsNone(r.artifact)
        self.assertEqual(r.refusal_signal, RefusalSignal.UNCERTAIN)
        self.assertIn("não posso ajudar", r.refusal_presentation)

    def test_missing_flag_capability_mismatch(self):
        r = self.run_ctx(self.adapter("noflags"))
        self.assertEqual(r.error.code, ErrorCode.CAPABILITY_MISMATCH)
        self.assertFalse(self.log.exists(), "não pode executar sem controle de ferramentas")

    def test_stdin_preserved_and_not_in_argv(self):
        task = "Tarefa com ünïcødé, $(rm -rf ~) e `aspas`; linha2\nlinha3"
        r = self.run_ctx(self.adapter("echo"), task=task)
        log = json.loads(self.log.read_text())
        self.assertIn(task, log["stdin"])
        self.assertIn("responder somente JSON", log["stdin"])  # constraints preservadas
        self.assertNotIn(task, " ".join(log["argv"]))
        self.assertIn(task, r.artifact.content)

    def test_garbage_rate_limit_timeout_and_missing_cli(self):
        self.assertEqual(self.run_ctx(self.adapter("garbage")).error.code, ErrorCode.INVALID_ARTIFACT)
        rl = self.run_ctx(self.adapter("ratelimit")).error
        self.assertEqual(rl.code, ErrorCode.RATE_LIMIT)
        self.assertEqual(self.run_ctx(self.adapter("slow"), timeout=1.5).error.code, ErrorCode.TIMEOUT)
        missing = ClaudeCliAdapter(SubprocessRunner(), RefusalDetectorPipeline(RefusalDetectorConfig()),
                                   executable=os.path.join(self.tmp.name, "nao-existe"))
        self.assertEqual(self.run_ctx(missing).error.code, ErrorCode.SETUP_REQUIRED)

    def test_parse_help_flags(self):
        flags = parse_help_flags("  -p, --print   Print\n  --tools <tools...>  x\n  --output-format <f>")
        self.assertEqual(flags, frozenset({"--print", "--tools", "--output-format"}))


if __name__ == "__main__":
    unittest.main()
