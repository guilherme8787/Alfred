"""EXC-04: normalização de artefatos sem execução."""
import os
import tempfile
import unittest
from pathlib import Path

from harness.contracts.errors import ErrorCode, HarnessError, ResultSource, ValidatorMode
from harness.contracts.result import Artifact
from harness.execution.artifacts import find_fences, for_validator, normalize_artifact


def norm(raw, **kw):
    return normalize_artifact(raw, producer=ResultSource.LOCAL_SUBAGENT, model="m", request_id="r", **kw)


class ArtifactTest(unittest.TestCase):
    def code(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info.code

    def test_text_intact_without_permission(self):
        raw = "Aqui:\n```json\n{\"a\": 1}\n```\nfim  \n"
        a = norm(raw)
        self.assertEqual(a.content, raw)
        self.assertEqual((a.media_type, a.producer, a.model, a.request_id),
                         ("text/plain", ResultSource.LOCAL_SUBAGENT, "m", "r"))

    def test_single_block_stripped_only_when_allowed(self):
        a = norm("```python\nprint('x')\n```", strip_fence=True)
        self.assertEqual(a.content, "print('x')")
        no_fence = "print('x')\n"
        self.assertEqual(norm(no_fence, strip_fence=True).content, no_fence)

    def test_multiple_blocks_preserved_or_rejected(self):
        raw = "```json\n{\"a\":1}\n```\ntexto\n```json\n{\"b\":2}\n```"
        self.assertEqual(norm(raw).content, raw)  # preservado sem modo de strip
        self.assertEqual(self.code(lambda: norm(raw, strip_fence=True)), ErrorCode.INVALID_ARTIFACT)
        self.assertEqual(len(find_fences(raw)), 2)

    def test_empty_invalid(self):
        for raw in ("", "  \n\t", None):
            self.assertEqual(self.code(lambda r=raw: norm(r)), ErrorCode.INVALID_ARTIFACT)
        self.assertEqual(self.code(lambda: norm("```json\n \n```", strip_fence=True)), ErrorCode.INVALID_ARTIFACT)
        self.assertEqual(self.code(lambda: norm("x" * 100, max_bytes=10)), ErrorCode.INVALID_ARTIFACT)

    def test_no_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "pwned"
            code = f"```python\nimport os\nopen({str(marker)!r}, 'w').write('x')\nos.system('touch {marker}')\n```"
            a = for_validator(Artifact(code, "text/plain", ResultSource.FRONTIER_CLI, None, "r"), ValidatorMode.PYTHON)
            self.assertIn("os.system", a.content)
            self.assertFalse(marker.exists())
            self.assertEqual(a.media_type, "text/x-python")

    def test_for_validator_modes(self):
        art = Artifact("```json\n[1]\n```", "text/plain", ResultSource.FRONTIER_CLI, "c", "r")
        self.assertEqual(for_validator(art, ValidatorMode.JSON).content, "[1]")
        self.assertEqual(for_validator(art, ValidatorMode.NONE).content, art.content)  # none não remove
        self.assertEqual(for_validator(art, ValidatorMode.JSON, strip_fence=False).content, art.content)
        self.assertEqual(for_validator(art, ValidatorMode.BASH).media_type, "text/x-shellscript")


if __name__ == "__main__":
    unittest.main()
