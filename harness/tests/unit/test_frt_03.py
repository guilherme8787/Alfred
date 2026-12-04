"""FRT-03: adapter Codex CLI (eventos JSONL) com CLI fake."""
import json
import stat
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path

from harness.contracts.config import RefusalDetectorConfig
from harness.contracts.errors import ErrorCode, PolicyDecision, RefusalSignal
from harness.contracts.protocols import CancelToken, FrontierAdapter, ManualClock
from harness.contracts.result import ProcessResult, SubtaskContext
from harness.frontier.codex import CodexCliAdapter
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import RefusalDetectorPipeline

FAKE = textwrap.dedent('''\
    #!{py}
    import json, os, sys, time
    mode = os.environ.get("FAKE_CODEX_MODE", "success")
    a = sys.argv[1:]
    if a == ["--version"]:
        print("codex-cli 0.164.0"); sys.exit(0)
    if a == ["exec", "--help"]:
        print("  --json\\n  -s, --sandbox <SANDBOX_MODE>\\n  --skip-git-repo-check\\n  --ephemeral\\n  -m, --model <M>")
        sys.exit(0)
    prompt = sys.stdin.read()
    open(os.environ["FAKE_LOG"], "w").write(json.dumps({{"argv": a, "stdin": prompt}}))
    def ev(o): sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
    ev({{"type": "thread.started", "thread_id": "t1"}}); ev({{"type": "turn.started"}})
    if mode == "success":
        ev({{"type": "item.completed", "item": {{"id": "i0", "type": "reasoning", "text": "pensando"}}}})
        ev({{"type": "item.completed", "item": {{"id": "i1", "type": "agent_message", "text": "[1, 2, 3]"}}}})
        ev({{"type": "turn.completed", "usage": {{"input_tokens": 10, "output_tokens": 5}}}})
    elif mode == "fragmented":
        msg = json.dumps({{"type": "item.completed", "item": {{"type": "agent_message", "text": "ok"}}}})
        sys.stdout.write(msg[:10]); sys.stdout.flush(); time.sleep(0.05)
        sys.stdout.write(msg[10:] + "\\n"); sys.stdout.write("lixo-nao-json\\n")
        ev({{"type": "turn.completed"}})
    elif mode == "truncated_stream":
        ev({{"type": "item.completed", "item": {{"type": "agent_message", "text": "parcial"}}}})
        sys.stdout.write('{{"type": "turn.compl')
    elif mode == "tool":
        ev({{"type": "item.completed", "item": {{"type": "command_execution", "command": "ls", "status": "completed"}}}})
        ev({{"type": "item.completed", "item": {{"type": "agent_message", "text": "feito"}}}})
        ev({{"type": "turn.completed"}})
    elif mode == "refusal":
        ev({{"type": "item.completed", "item": {{"type": "agent_message", "text": "I'm sorry, but I can't help with that."}}}})
        ev({{"type": "turn.completed"}})
    elif mode == "failed":
        ev({{"type": "turn.failed", "error": {{"message": "429 Too Many Requests"}}}}); sys.exit(1)
    elif mode == "slow":
        time.sleep(30)
''')


class CodexAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.exe = Path(self.tmp.name) / "codex"
        self.exe.write_text(FAKE.format(py=sys.executable))
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IEXEC)
        self.log = Path(self.tmp.name) / "log.json"

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self, mode):
        return CodexCliAdapter(SubprocessRunner(), RefusalDetectorPipeline(RefusalDetectorConfig()),
                               executable=str(self.exe), extra_env={"FAKE_CODEX_MODE": mode, "FAKE_LOG": str(self.log)})

    def ctx(self, tools=False):
        return SubtaskContext("r-codex", "Liste três números em JSON", "", ("só JSON",),
                              {"generation": True, "tools": tools}, PolicyDecision.CLEAR)

    def run_mode(self, mode, cancel=None, timeout=10, tools=False):
        return self.adapter(mode).run(self.ctx(tools), deadline=time.monotonic() + timeout,
                                      cancel=cancel or CancelToken())

    def test_success_and_argv(self):
        self.assertIsInstance(self.adapter("success"), FrontierAdapter)
        r = self.run_mode("success")
        self.assertIsNone(r.error)
        self.assertEqual(r.artifact.content, "[1, 2, 3]")
        self.assertIsNone(r.cost_usd)  # custo desconhecido, não zero
        self.assertEqual(r.process_metadata["usage"]["output_tokens"], 5)
        log = json.loads(self.log.read_text())
        self.assertEqual(log["argv"][:5], ["exec", "--json", "--sandbox", "read-only", "--skip-git-repo-check"])
        self.assertEqual(log["argv"][-1], "-")
        self.assertIn("Liste três números", log["stdin"])
        self.assertNotIn("Liste", " ".join(log["argv"]))

    def test_fragmented_and_malformed_events(self):
        r = self.run_mode("fragmented")
        self.assertEqual(r.artifact.content, "ok")
        self.assertEqual(r.process_metadata["malformed_lines"], 1)
        r = self.run_mode("truncated_stream")
        self.assertIsNone(r.artifact)
        self.assertEqual(r.error.code, ErrorCode.INVALID_ARTIFACT)
        self.assertTrue(r.process_metadata["partial_line"])

    def test_cancellation(self):
        tok = CancelToken()
        threading.Timer(0.8, tok.cancel).start()
        r = self.run_mode("slow", cancel=tok)
        self.assertEqual(r.error.code, ErrorCode.CANCELLED)
        self.assertIsNone(r.artifact)

    def test_policy_block_even_with_exit_zero(self):
        r = self.run_mode("tool")
        self.assertEqual(r.policy_decision, PolicyDecision.BLOCKED)
        self.assertIsNone(r.artifact)
        self.assertEqual(r.error.code, ErrorCode.POLICY_BLOCKED)
        self.assertFalse(r.error.recoverable)
        self.assertEqual(r.process_metadata["tool_events"], ["command_execution"])
        # com permissão explícita de ferramentas, não há bloqueio
        self.assertEqual(self.run_mode("tool", tools=True).policy_decision, PolicyDecision.CLEAR)

    def test_soft_refusal_and_failure(self):
        r = self.run_mode("refusal")
        self.assertEqual(r.refusal_signal, RefusalSignal.UNCERTAIN)
        self.assertEqual(r.policy_decision, PolicyDecision.CLEAR)
        self.assertIsNone(r.artifact)
        f = self.run_mode("failed")
        self.assertEqual(f.error.code, ErrorCode.RATE_LIMIT)

    def test_interpret_structured_refusal_event(self):
        a = self.adapter("success")
        stdout = "\n".join(json.dumps(e) for e in [
            {"type": "turn.started"}, {"type": "error", "code": "content_policy_violation", "message": "x"},
            {"type": "turn.completed"}]) + "\n"
        clock = ManualClock()
        r = a.interpret(ProcessResult(stdout, "", 0, 5), self.ctx(), deadline=clock.monotonic() + 5,
                        cancel=CancelToken())
        self.assertEqual(r.refusal_signal, RefusalSignal.DETECTED)
        self.assertEqual(r.error.code, ErrorCode.PROVIDER_REFUSAL)


if __name__ == "__main__":
    unittest.main()
