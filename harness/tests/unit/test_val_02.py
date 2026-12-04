"""VAL-02: validador sintático Python sem execução."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness.contracts.errors import ResultSource, ValidationLevel
from harness.contracts.protocols import CancelToken, Validator
from harness.contracts.result import Artifact
from harness.validators.python import PythonSyntaxValidator


def check(code, **kw):
    return PythonSyntaxValidator(**kw).validate(Artifact(code, "text/x-python", ResultSource.LOCAL_SUBAGENT, None, "r"),
                                                deadline=1e12, cancel=CancelToken())


class PythonValidatorTest(unittest.TestCase):
    def test_valid_code(self):
        self.assertIsInstance(PythonSyntaxValidator(), Validator)
        r = check("def soma(a, b):\n    return a + b\n\nmatch 1:\n    case 1:\n        pass\n")
        self.assertTrue(r.passed)
        self.assertEqual((r.level, r.validator_id), (ValidationLevel.SYNTAX, "python"))

    def test_syntax_error_line_col(self):
        r = check("x = 1\ndef f(:\n    pass\n")
        self.assertFalse(r.passed)
        self.assertIn("linha 2", r.errors[0])
        self.assertIn("coluna", r.errors[0])
        self.assertFalse(check("").passed)
        self.assertFalse(check("x = '\x00'\x00").passed)

    def test_file_creating_code_only_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "criado.txt"
            code = (f"open({str(marker)!r}, 'w').write('x')\nimport os\nos.system('touch {marker}')\n"
                    "import antigravity_inexistente_xyz\n")
            with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("execução")):
                r = check(code)
            self.assertTrue(r.passed)
            self.assertFalse(marker.exists())
            self.assertNotIn("antigravity_inexistente_xyz", sys.modules)

    def test_no_external_effect_and_limits(self):
        r = check("import modulo_do_artefato_xyz\nraise SystemExit(1)\n")
        self.assertTrue(r.passed)  # SystemExit não foi levantado: nada executou
        self.assertNotIn("modulo_do_artefato_xyz", sys.modules)
        self.assertFalse(check("x=1\n" * 100, max_bytes=10).passed)
        self.assertFalse(check("(" * 1000 + ")" * 1000).passed)


if __name__ == "__main__":
    unittest.main()
