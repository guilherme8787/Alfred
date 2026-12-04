"""VAL-05: schema versionado, testes funcionais via sandbox e níveis separados."""
import subprocess
import unittest
from unittest import mock

from harness.contracts.errors import ErrorCode, HarnessError, ResultSource, ValidationLevel
from harness.contracts.protocols import CancelToken, Validator
from harness.contracts.result import Artifact, ProcessResult, ValidationReport
from harness.execution.isolation import ContainerSandbox, UnavailableSandbox
from harness.validators.functional import (
    FunctionalTestValidator, LayeredValidator, SchemaDefinition, SchemaValidator,
)

SCHEMA = SchemaDefinition("pessoa", "1.0", {
    "type": "object", "required": ["nome", "idade"], "additionalProperties": False,
    "properties": {"nome": {"type": "string", "minLength": 1}, "idade": {"type": "integer", "minimum": 0},
                   "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3}}})


def art(text):
    return Artifact(text, "application/json", ResultSource.LOCAL_SUBAGENT, None, "r")


def run(v, text, cancel=None):
    return v.validate(art(text), deadline=1e12, cancel=cancel or CancelToken())


class FakeSandbox:
    def __init__(self, result=None, available=True):
        self.result, self._available, self.calls = result, available, []

    def available(self):
        return self._available

    def run(self, argv, files, *, deadline, cancel):
        self.calls.append((list(argv), dict(files)))
        return self.result


class SyntaxOk:
    def validate(self, artifact, *, deadline, cancel):
        return ValidationReport(True, ValidationLevel.SYNTAX, (), "py", 0)


class SchemaTest(unittest.TestCase):
    def test_schema_pass_and_incompatible_artifact(self):
        v = SchemaValidator(SCHEMA, expected_version="1.0")
        self.assertIsInstance(v, Validator)
        r = run(v, '{"nome": "Ana", "idade": 30, "tags": ["a"]}')
        self.assertEqual((r.passed, r.level), (True, ValidationLevel.SCHEMA))
        r = run(v, '{"nome": "", "idade": -1, "extra": 1, "tags": [1]}')
        self.assertFalse(r.passed)
        self.assertEqual(r.level, ValidationLevel.SCHEMA)
        self.assertEqual(len(r.errors), 4)
        r = run(v, '{"nome": "x", "idade": true}')
        self.assertFalse(r.passed)  # bool não é integer
        r = run(v, "{quebrado")
        self.assertEqual((r.passed, r.level), (False, ValidationLevel.SYNTAX))  # nível de sintaxe, não schema

    def test_incompatible_schema_rejected_at_config(self):
        with self.assertRaises(HarnessError):
            SchemaValidator(SchemaDefinition("x", "1", {"type": "string", "pattern": "^a+$"}))
        with self.assertRaises(HarnessError):
            SchemaValidator(SCHEMA, expected_version="2.0")
        with self.assertRaises(HarnessError):
            SchemaValidator(SchemaDefinition("x", "1", {"type": "object"}, format="draft-2020-12"))


class FunctionalTest(unittest.TestCase):
    def fv(self, sandbox):
        return FunctionalTestValidator("tests.soma", sandbox, command=["python", "-m", "pytest", "-q"],
                                       test_files={"test_soma.py": b"from artifact import soma\n"})

    def test_failing_test(self):
        sbx = FakeSandbox(ProcessResult("", "AssertionError: 3 != 4", 1, 10))
        r = run(self.fv(sbx), "def soma(a,b): return a-b")
        self.assertEqual((r.passed, r.level), (False, ValidationLevel.FUNCTIONAL))
        self.assertIn("AssertionError", r.errors[0])
        argv, files = sbx.calls[0]
        self.assertEqual(set(files), {"test_soma.py", "artifact.py"})

    def test_passing_test_is_functional_level(self):
        r = run(self.fv(FakeSandbox(ProcessResult("1 passed", "", 0, 10))), "def soma(a,b): return a+b")
        self.assertEqual((r.passed, r.level), (True, ValidationLevel.FUNCTIONAL))

    def test_timeout(self):
        r = run(self.fv(FakeSandbox(ProcessResult("", "", None, 10, timed_out=True))), "x")
        self.assertFalse(r.passed)
        self.assertIn("timeout", r.errors[0])

    def test_sandbox_absent_never_runs_on_host(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("host")), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("host")):
            for sbx in (UnavailableSandbox(), ContainerSandbox("img", engine="engine-ausente-xyz"),
                        FakeSandbox(available=False)):
                r = run(self.fv(sbx), "def soma(a,b): return a+b")
                self.assertFalse(r.passed)
                self.assertEqual(r.level, ValidationLevel.UNCHECKED)
                self.assertIn("sandbox_unavailable", r.errors[0])
                self.assertFalse(r.validates)

    def test_layers_not_confused(self):
        sbx = FakeSandbox(ProcessResult("", "falhou", 1, 1))
        layered = LayeredValidator("pipeline", [SyntaxOk(), SchemaValidator(SCHEMA), self.fv(sbx)])
        r = run(layered, '{"nome": "Ana"}')
        self.assertEqual((r.passed, r.level), (False, ValidationLevel.SCHEMA))
        self.assertEqual(sbx.calls, [])  # funcional não roda se schema falhou
        r = run(layered, '{"nome": "Ana", "idade": 1}')
        self.assertEqual((r.passed, r.level), (False, ValidationLevel.FUNCTIONAL))
        ok = LayeredValidator("p", [SyntaxOk(), SchemaValidator(SCHEMA)])
        self.assertEqual(run(ok, '{"nome": "A", "idade": 1}').level, ValidationLevel.SCHEMA)


if __name__ == "__main__":
    unittest.main()
