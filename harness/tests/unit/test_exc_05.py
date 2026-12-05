"""EXC-05: limites, workspace, sandbox fail closed."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import CancelToken, Sandbox
from harness.execution.isolation import (
    ContainerSandbox, ExecutionLimits, TempWorkspace, UnavailableSandbox, assert_safe_container_argv, run_worker,
)

FAKE_ENGINE = """#!{py}
import json, os, sys
json.dump({{"argv": sys.argv[1:], "files": sorted(os.listdir("."))}}, open(os.environ.get("LOG", "/dev/null"), "w"))
print("ok")
"""


class IsolationTest(unittest.TestCase):
    def code(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info.code

    def test_timeout_kills_worker(self):
        t0 = time.monotonic()
        r = run_worker([sys.executable, "-c", "import time;time.sleep(30)"], cwd=None,
                       deadline=time.monotonic() + 0.3, cancel=CancelToken(), max_output_bytes=100)
        self.assertTrue(r.timed_out)
        self.assertIsNone(r.exit_code)
        self.assertLess(time.monotonic() - t0, 5)
        tok = CancelToken()
        threading.Timer(0.2, tok.cancel).start()
        r = run_worker([sys.executable, "-c", "import time;time.sleep(30)"], cwd=None,
                       deadline=time.monotonic() + 10, cancel=tok, max_output_bytes=100)
        self.assertTrue(r.cancelled)
        r = run_worker([sys.executable, "-c", "print('x'*10000)"], cwd=None, deadline=time.monotonic() + 10,
                       cancel=CancelToken(), max_output_bytes=100)
        self.assertTrue(r.truncated)

    def test_cleanup_on_error_and_traversal_refused(self):
        with self.assertRaises(HarnessError) as cm:
            with TempWorkspace() as ws:
                root = ws.path
                ws.write({"ok.txt": b"1"})
                self.assertTrue((root / "ok.txt").exists())
                ws.write({"../escape.txt": b"x"})
        self.assertEqual(cm.exception.info.code, ErrorCode.PATH_NOT_ALLOWED)
        self.assertFalse(root.exists())
        self.assertFalse((root.parent / "escape.txt").exists())
        for bad in ("/etc/passwd", "a/../../b", "", "a\\..\\b"):
            with TempWorkspace() as ws:
                self.assertEqual(self.code(lambda b=bad: ws.write({b: b"x"})), ErrorCode.PATH_NOT_ALLOWED)

    def test_functional_validation_never_falls_back_to_host(self):
        sbx = ContainerSandbox("python:3.12-slim", engine="engine-inexistente-xyz")
        self.assertIsInstance(sbx, Sandbox)
        self.assertFalse(sbx.available())
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("host execution")):
            self.assertEqual(self.code(lambda: sbx.run(["python", "t.py"], {"t.py": b"print(1)"},
                                                       deadline=time.monotonic() + 5, cancel=CancelToken())),
                             ErrorCode.SANDBOX_UNAVAILABLE)
            self.assertEqual(self.code(lambda: UnavailableSandbox().run(["x"], {}, deadline=1e9,
                                                                        cancel=CancelToken())),
                             ErrorCode.SANDBOX_UNAVAILABLE)

    def test_container_argv_is_locked_down(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Path(tmp) / "podman"
            engine.write_text(FAKE_ENGINE.format(py=sys.executable))
            engine.chmod(engine.stat().st_mode | stat.S_IEXEC)
            log = Path(tmp) / "log.json"
            sbx = ContainerSandbox("python:3.12-slim", engine="podman",
                                   which=lambda name: str(engine) if name == "podman" else None,
                                   limits=ExecutionLimits(timeout_s=5, memory_mib=256, pids=32))
            with mock.patch.dict(os.environ, {"LOG": str(log)}):
                r = run_worker(sbx.build_argv(tmp, ["python", "t.py"]), cwd=tmp, deadline=time.monotonic() + 5,
                               cancel=CancelToken(), max_output_bytes=1000, env={"LOG": str(log), "PATH": "/usr/bin"})
            self.assertEqual(r.stdout.strip(), "ok")
            argv = json.loads(log.read_text())["argv"]
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                     "--pids-limit=32", "--memory=256m", "--pull=never", f"--user={os.getuid()}:{os.getgid()}"):
            self.assertIn(flag, argv)
        self.assertFalse([a for a in argv if "privileged" in a or "docker.sock" in a or a == "--network=host"])

    def test_forbidden_flags_rejected(self):
        for argv in (["podman", "run", "--privileged"], ["docker", "run", "--network=host"],
                     ["docker", "run", "-v", "/var/run/docker.sock:/var/run/docker.sock"],
                     ["docker", "run", "--pid=host"], ["docker", "run", "-v", "/:/host"],
                     ["docker", "run", "--cap-add=SYS_ADMIN"]):
            self.assertEqual(self.code(lambda a=argv: assert_safe_container_argv(a)), ErrorCode.INVALID_CONFIG)

    def test_limits_validation(self):
        self.assertEqual(self.code(lambda: ExecutionLimits(timeout_s=0)), ErrorCode.INVALID_CONFIG)
        self.assertFalse(ExecutionLimits().network)


if __name__ == "__main__":
    unittest.main()
