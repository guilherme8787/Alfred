"""VAL-01: validador JSON estrito."""
import unittest

from harness.contracts.errors import ResultSource, ValidationLevel
from harness.contracts.protocols import CancelToken, Validator
from harness.contracts.result import Artifact
from harness.validators.json import JsonValidator


def check(text, **kw):
    art = Artifact(text, "application/json", ResultSource.LOCAL_SUBAGENT, None, "r")
    return JsonValidator(**kw).validate(art, deadline=1e12, cancel=CancelToken())


class JsonValidatorTest(unittest.TestCase):
    def test_valid_object_list_primitives(self):
        self.assertIsInstance(JsonValidator(), Validator)
        for text in ('{"a": [1, 2, {"b": null}]}', "[1, 2]", "42", '"texto"', "true", "null", " -1.5e3 "):
            r = check(text)
            self.assertTrue(r.passed, text)
            self.assertEqual((r.level, r.validator_id), (ValidationLevel.SYNTAX, "json"))
            self.assertTrue(r.validates)

    def test_broken_json_with_location(self):
        r = check('{"a": 1,\n "b": }')
        self.assertFalse(r.passed)
        self.assertIn("linha 2", r.errors[0])
        self.assertIn("coluna", r.errors[0])
        for bad in ("{'a': 1}", "[1, 2,]", '{"a": 1} extra', "", "```json\n{}\n```"):
            self.assertFalse(check(bad).passed, bad)

    def test_nan_infinity_rejected(self):
        for bad in ("NaN", '{"x": Infinity}', "[-Infinity]"):
            r = check(bad)
            self.assertFalse(r.passed)
            self.assertIn("constante", r.errors[0])

    def test_duplicate_keys_rejected(self):
        self.assertIn("duplicada", check('{"a": 1, "a": 2}').errors[0])

    def test_limits(self):
        r = check('"' + "x" * 200 + '"', max_bytes=100)
        self.assertFalse(r.passed)
        self.assertIn("excede 100 bytes", r.errors[0])
        deep = "[" * 70 + "]" * 70
        self.assertFalse(check(deep).passed)
        self.assertTrue(check("[" * 10 + "]" * 10, max_depth=10).passed)
        self.assertFalse(check("[" * 100000 + "]" * 100000).passed)  # sem RecursionError não tratado

    def test_no_runtime_needed(self):
        # validação pura em memória: nenhum processo, rede ou runtime
        import subprocess
        from unittest import mock
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.assertTrue(check("{}").passed)


if __name__ == "__main__":
    unittest.main()
