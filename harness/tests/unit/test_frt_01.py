"""FRT-01: executor de subprocessos sem shell, stdin para prompt, limites."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import CancelToken, ProcessRunner, SystemClock
from harness.frontier.executor import SubprocessRunner, truncation_error

PY = sys.executable


def run(runner, argv, stdin=b"", timeout=10, cancel=None, max_bytes=1 << 20, cwd=None, env=None):
    return runner.run(argv, stdin=stdin, cwd=cwd, env=env, deadline=time.monotonic() + timeout,
                      cancel=cancel or CancelToken(), max_output_bytes=max_bytes)


class ExecutorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runner = SubprocessRunner(allowed_cwds=[self.tmp.name])

    def tearDown(self):
        self.tmp.cleanup()

    def test_is_process_runner(self):
        self.assertIsInstance(self.runner, ProcessRunner)

    def test_metacharacters_are_data(self):
        marker = Path(self.tmp.name) / "pwned"
        evil = f"$(touch {marker}); `touch {marker}` && echo x | cat > {marker}"
        r = run(self.runner, [PY, "-c", "import sys;print(sys.argv[1])", evil], cwd=self.tmp.name)
        self.assertEqual(r.exit_code, 0)
        self.assertEqual(r.stdout.strip(), evil)
        self.assertFalse(marker.exists())
        with self.assertRaises(HarnessError):
            run(self.runner, "echo hi")  # string única => recusado (sem shell)

    def test_prompt_goes_through_stdin_not_argv(self):
        prompt = "PROMPT-SECRETO-123 ; rm -rf /"
        code = "import sys,json;print(json.dumps({'argv':sys.argv,'stdin':sys.stdin.read()}))"
        r = run(self.runner, [PY, "-c", code], stdin=prompt.encode())
        import json
        data = json.loads(r.stdout)
        self.assertEqual(data["stdin"], prompt)
        self.assertNotIn(prompt, " ".join(data["argv"]))

    def test_stdout_overflow_truncated_with_explicit_error(self):
        r = run(self.runner, [PY, "-c", "import sys;sys.stdout.write('a'*200000);sys.stdout.flush()"], max_bytes=1000)
        self.assertTrue(r.truncated)
        self.assertEqual(len(r.stdout), 1000)
        err = truncation_error(r)
        self.assertEqual(err.info.code, ErrorCode.OUTPUT_TRUNCATED)
        self.assertIsNone(truncation_error(run(self.runner, [PY, "-c", "print(1)"])))

    def test_cwd_must_be_authorized(self):
        with self.assertRaises(HarnessError) as cm:
            run(self.runner, [PY, "-c", "print(1)"], cwd="/")
        self.assertEqual(cm.exception.info.code, ErrorCode.PATH_NOT_ALLOWED)
        with self.assertRaises(HarnessError):
            run(self.runner, [PY, "-c", "print(1)"], cwd=os.path.join(self.tmp.name, "..", ".."))
        sub = Path(self.tmp.name) / "sub"
        sub.mkdir()
        r = run(self.runner, [PY, "-c", "import os;print(os.getcwd())"], cwd=str(sub))
        self.assertEqual(Path(r.stdout.strip()).resolve(), sub.resolve())

    def test_minimal_environment(self):
        runner = SubprocessRunner(base_env={"PATH": os.environ["PATH"], "ANTHROPIC_API_KEY": "sk-canary-x",
                                            "HOME": "/tmp"})
        r = run(runner, [PY, "-c", "import os;print(sorted(os.environ))"], env={"EXTRA": "1"})
        self.assertNotIn("ANTHROPIC_API_KEY", r.stdout)
        self.assertIn("EXTRA", r.stdout)

    def test_timeout_and_monotonic_duration(self):
        t0 = time.monotonic()
        r = run(self.runner, [PY, "-c", "import time;time.sleep(30)"], timeout=0.3)
        self.assertTrue(r.timed_out)
        self.assertIsNone(r.exit_code)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertGreaterEqual(r.duration_ms, 250)

    def test_cancel(self):
        tok = CancelToken()
        import threading
        threading.Timer(0.2, tok.cancel).start()
        r = run(self.runner, [PY, "-c", "import time;time.sleep(30)"], cancel=tok)
        self.assertTrue(r.cancelled)
        self.assertFalse(r.timed_out)
        tok2 = CancelToken()
        tok2.cancel()
        with self.assertRaises(HarnessError) as cm:
            run(self.runner, [PY, "-c", "print(1)"], cancel=tok2)
        self.assertEqual(cm.exception.info.code, ErrorCode.CANCELLED)

    def test_missing_executable_and_invalid_utf8(self):
        with self.assertRaises(HarnessError) as cm:
            run(self.runner, ["/nonexistent/claude-cli"])
        self.assertEqual(cm.exception.info.code, ErrorCode.SETUP_REQUIRED)
        r = run(self.runner, [PY, "-c", "import sys;sys.stdout.buffer.write(b'ok\\xff')"])
        self.assertTrue(r.stdout_lossy)
        self.assertTrue(r.stdout.startswith("ok"))

    def test_nonzero_exit_preserved(self):
        r = run(self.runner, [PY, "-c", "import sys;sys.stderr.write('falha');sys.exit(3)"])
        self.assertEqual(r.exit_code, 3)
        self.assertEqual(r.stderr, "falha")
        self.assertIsInstance(SystemClock().monotonic(), float)


if __name__ == "__main__":
    unittest.main()
