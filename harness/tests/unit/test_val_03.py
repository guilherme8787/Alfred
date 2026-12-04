"""VAL-03: validador sintático Bash."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness.contracts.errors import ResultSource, ValidationLevel
from harness.contracts.protocols import CancelToken, Validator
from harness.contracts.result import Artifact
from harness.validators.bash import BashSyntaxValidator

HAS_BASH = shutil.which("bash") is not None


def check(script, **kw):
    return BashSyntaxValidator(**kw).validate(Artifact(script, "text/x-shellscript", ResultSource.FRONTIER_CLI,
                                                       None, "r"), deadline=1e12, cancel=CancelToken())


@unittest.skipUnless(HAS_BASH, "bash ausente no ambiente")
class BashRealTest(unittest.TestCase):
    def test_valid_and_unclosed_quote(self):
        self.assertIsInstance(BashSyntaxValidator(), Validator)
        r = check("#!/bin/bash\nfor i in 1 2; do\n  echo \"$i\"\ndone\n")
        self.assertTrue(r.passed)
        self.assertEqual(r.level, ValidationLevel.SYNTAX)
        r = check("echo 'aberta\nls\n")
        self.assertFalse(r.passed)
        self.assertEqual(r.level, ValidationLevel.SYNTAX)
        self.assertTrue(r.errors[0])

    def test_command_substitution_not_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "executado"
            r = check(f"x=$(touch {marker})\n`touch {marker}`\ntouch {marker}\n")
            self.assertTrue(r.passed)
            self.assertFalse(marker.exists())

    def test_environment_does_not_inject_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "injetado"
            hook = Path(tmp) / "hook.sh"
            hook.write_text(f"touch {marker}\n")
            env = {"BASH_ENV": str(hook), "ENV": str(hook), "BASH_FUNC_echo%%": f"() {{ touch {marker}; }}"}
            with mock.patch.dict(os.environ, env):
                self.assertTrue(check("echo ok\n").passed)
            self.assertFalse(marker.exists())


class BashFakeTest(unittest.TestCase):
    def test_missing_bash_is_unavailable_not_pass(self):
        r = check("echo ok", which=lambda name: None)
        self.assertFalse(r.passed)
        self.assertEqual(r.level, ValidationLevel.UNCHECKED)
        self.assertIn("validation_unavailable", r.errors[0])
        self.assertFalse(r.validates)

    def test_runner_receives_stdin_minimal_env_and_timeout(self):
        seen = {}

        def run(argv, stdin, env, timeout):
            seen.update(argv=list(argv), stdin=stdin, env=dict(env), timeout=timeout)
            return 0, ""
        r = check("echo $HOME", bash_path="/bin/bash", run=run, timeout_s=3)
        self.assertTrue(r.passed)
        self.assertEqual(seen["argv"], ["/bin/bash", "--noprofile", "--norc", "-n"])
        self.assertEqual(seen["stdin"], b"echo $HOME")
        self.assertNotIn("BASH_ENV", seen["env"])
        self.assertLessEqual(seen["timeout"], 3)

    def test_timeout_is_unavailable(self):
        r = check("echo", bash_path="/bin/bash", run=lambda *a: (None, "timeout"))
        self.assertFalse(r.passed)
        self.assertEqual(r.level, ValidationLevel.UNCHECKED)


if __name__ == "__main__":
    unittest.main()
