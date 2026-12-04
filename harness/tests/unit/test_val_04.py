"""VAL-04: registro de validadores customizados."""
import unittest

from harness.contracts.errors import (
    ErrorCode, HarnessError, HarnessStatus, ResultSource, ValidationLevel, ValidatorMode,
)
from harness.contracts.protocols import CancelToken, ValidatorRegistry
from harness.contracts.result import Artifact, HarnessResult, ValidationReport
from harness.validators.registry import ValidatorRegistryImpl

ART = Artifact("conteúdo qualquer", "text/plain", ResultSource.FRONTIER_CLI, None, "r")


def validate(v, art=ART, cancel=None):
    return v.validate(art, deadline=1e12, cancel=cancel or CancelToken())


class OkValidator:
    def validate(self, artifact, *, deadline, cancel):
        return ValidationReport(True, ValidationLevel.SYNTAX, (), "ok", 0)


class RegistryTest(unittest.TestCase):
    def code(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info.code

    def test_duplicate_id_rejected(self):
        reg = ValidatorRegistryImpl()
        self.assertIsInstance(reg, ValidatorRegistry)
        reg.register_callable("meu.schema", lambda a: True)
        self.assertEqual(self.code(lambda: reg.register_callable("meu.schema", lambda a: True)),
                         ErrorCode.INVALID_CONFIG)

    def test_callback_failure_normalized(self):
        reg = ValidatorRegistryImpl()

        def boom(artifact):
            raise RuntimeError("token=sk-supersecret123456 caiu")
        reg.register_callable("boom", boom)
        reg.register_callable("ruim", lambda a: "sim")
        r = validate(reg.resolve(ValidatorMode.CUSTOM, "boom"))
        self.assertFalse(r.passed)
        self.assertIn("RuntimeError", r.errors[0])
        self.assertNotIn("supersecret", r.errors[0])
        self.assertFalse(validate(reg.resolve(ValidatorMode.CUSTOM, "ruim")).passed)
        tok = CancelToken()
        tok.cancel()
        with self.assertRaises(HarnessError) as cm:
            validate(reg.resolve(ValidatorMode.CUSTOM, "boom"), cancel=tok)
        self.assertEqual(cm.exception.info.code, ErrorCode.CANCELLED)

    def test_none_mode_never_valid(self):
        r = validate(ValidatorRegistryImpl().resolve(ValidatorMode.NONE, None))
        self.assertTrue(r.passed)
        self.assertEqual(r.level, ValidationLevel.UNCHECKED)
        self.assertFalse(r.validates)
        res = HarnessResult("r", HarnessStatus.PRODUCED_UNCHECKED, ResultSource.FRONTIER_CLI, output=ART.content,
                            attempts=1, frontier_attempts=1)
        self.assertFalse(res.valid)
        self.assertIsNone(res.tool_result)
        empty = Artifact(" ", "text/plain", ResultSource.FRONTIER_CLI, None, "r")
        self.assertFalse(validate(ValidatorRegistryImpl().resolve("none", None), empty).passed)

    def test_custom_never_imported_from_payload(self):
        reg = ValidatorRegistryImpl()
        self.assertEqual(self.code(lambda: reg.register("x", "os.system")), ErrorCode.INVALID_CONFIG)
        self.assertEqual(self.code(lambda: reg.register_callable("y", "harness.evil:validate")),
                         ErrorCode.INVALID_CONFIG)
        self.assertEqual(self.code(lambda: reg.resolve(ValidatorMode.CUSTOM, "os.path:exists")),
                         ErrorCode.INVALID_CONFIG)
        self.assertEqual(self.code(lambda: reg.resolve(ValidatorMode.CUSTOM, None)), ErrorCode.INVALID_CONFIG)
        self.assertEqual(self.code(lambda: reg.register("bad id!", OkValidator())), ErrorCode.INVALID_CONFIG)

    def test_builtins_and_unavailable(self):
        reg = ValidatorRegistryImpl({ValidatorMode.JSON: OkValidator()})
        self.assertTrue(validate(reg.resolve(ValidatorMode.JSON, None)).validates)
        r = validate(reg.resolve(ValidatorMode.BASH, None))
        self.assertFalse(r.passed)
        self.assertIn("validation_unavailable", r.errors[0])
        reg.register("schema.v1", OkValidator())
        self.assertTrue(validate(reg.resolve(ValidatorMode.JSON, "schema.v1")).passed)


if __name__ == "__main__":
    unittest.main()
