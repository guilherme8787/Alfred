"""QLT-04: empacotamento final, instalação em venv, documentação e CI offline."""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CANARY = "sk-canaryQLT04-0123456789"


def _env(**extra):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1", "PIP_NO_INPUT": "1",
           "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    env.update(extra)
    return env


class PackagingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import setuptools  # noqa: F401
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest("setuptools indisponível: build não verificado neste ambiente")
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        project = tmp / "project"
        shutil.copytree(ROOT, project, ignore=shutil.ignore_patterns("__pycache__", "build", "dist", "*.egg-info",
                                                                       ".venv", "venv"))
        (project / ".env").write_text(f"ANTHROPIC_API_KEY={CANARY}\n")
        cls.dist = tmp / "dist"
        for hook in ("build_wheel", "build_sdist"):  # processos separados: estado interno do setuptools
            code = f"from setuptools import build_meta as b; import sys; b.{hook}(sys.argv[1])"
            r = subprocess.run([sys.executable, "-c", code, str(cls.dist)], cwd=project, env=_env(HOME=str(tmp)),
                               capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise AssertionError(r.stdout[-2000:] + r.stderr[-2000:])
        cls.wheel = next(cls.dist.glob("alfred_harness-0.1.0-*.whl"))
        cls.sdist = next(cls.dist.glob("alfred[-_]harness-0.1.0.tar.gz"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_wheel_and_sdist_contents_without_secrets(self):
        with zipfile.ZipFile(self.wheel) as zf:
            names = zf.namelist()
            blob = b"".join(zf.read(n) for n in names)
            entry = zf.read(next(n for n in names if n.endswith("entry_points.txt"))).decode()
        for module in ("harness/orchestration/harness.py", "harness/integration/bridge.py",
                       "harness/frontier/failures.py", "harness/contracts/result.py"):
            self.assertIn(module, names)
        self.assertFalse([n for n in names if "tests/" in n or n.endswith(".env")])
        self.assertIn("harness-bridge = harness.integration.bridge:main", entry)
        with tarfile.open(self.sdist) as tf:
            snames = tf.getnames()
            sblob = b"".join(tf.extractfile(m).read() for m in tf.getmembers() if m.isfile())
        self.assertTrue(any(n.endswith("README.md") for n in snames))
        self.assertFalse([n for n in snames if n.endswith(".env")])
        for data in (blob, sblob):
            self.assertNotIn(CANARY.encode(), data)

    def test_install_wheel_in_temp_venv_and_import_api(self):
        venv = Path(self.tmp.name) / "venv"
        r = subprocess.run([sys.executable, "-m", "venv", str(venv)], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            self.skipTest("venv/ensurepip indisponível: instalação não verificada (" + r.stderr[-200:] + ")")
        py = venv / "bin" / "python"
        r = subprocess.run([str(py), "-m", "pip", "install", "--no-index", "--no-deps", str(self.wheel)],
                           capture_output=True, text=True, timeout=300, env=_env(HOME=self.tmp.name))
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        code = ("from harness.orchestration.harness import execute_harness, resume_with_choice;"
                "from harness.contracts.config import HarnessConfig;"
                "from harness.contracts.errors import HarnessStatus;"
                "import harness;print(harness.__version__, HarnessConfig().schema_version,"
                " HarnessStatus.AWAITING_USER_CHOICE.value)")
        r = subprocess.run([str(py), "-I", "-c", code], capture_output=True, text=True, timeout=120,
                           cwd=self.tmp.name, env=_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["0.1.0", "2", "awaiting_user_choice"])
        bridge = venv / "bin" / "harness-bridge"
        r = subprocess.run([str(bridge), "--state-dir", str(Path(self.tmp.name) / "st")],
                           input='{"schema_version": 1}', capture_output=True, text=True, timeout=120, env=_env())
        self.assertEqual(r.returncode, 3)
        self.assertEqual(json.loads(r.stdout)["error"]["code"], "unsupported_schema")


class DocsAndCiTest(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_docs_cover_schema_v2_and_choice_flow(self):
        schema = self.read("docs/SCHEMA_V2.md")
        for needle in ("schema_version", "awaiting_user_choice", "Encerrar", "Reformular pergunta",
                       "Consultar outra IA", "external_send", "cost_known", "HARNESS_BRIDGE_AUTH_SECRET",
                       "unsupported_schema", "Migração v1 → v2"):
            self.assertIn(needle, schema)
        readme = self.read("README.md")
        self.assertIn("não", readme)
        self.assertRegex(readme, r"não\s+implementa UI \(Wails")  # não alega UI Wails implementada
        self.assertNotRegex(readme + self.read("docs/INTEGRATION.md"), r"UI Wails (está )?implementada")
        self.assertIn("resume_with_choice", self.read("docs/INTEGRATION.md"))

    def test_evidence_lists_all_40_ids_and_consent_matrix(self):
        evidence = self.read("docs/EVIDENCE.md")
        ids = set(re.findall(r"^\| ((?:FND|FRT|HWD|RTM|EXC|VAL|ORC|QLT)-\d\d) \|", evidence, re.M))
        self.assertEqual(len(ids), 40)
        for i in range(1, 9):
            self.assertIn(f"| {i}. ", evidence)
        self.assertIn("Simulado × real", evidence)
        self.assertIn("não executado", evidence)  # smoke real separado da aprovação offline
        self.assertTrue(self.read("docs/LIMITATIONS.md").strip())
        self.assertIn("40/40", self.read("docs/FINAL_ACCEPTANCE.md"))

    def test_ci_offline(self):
        ci = (ROOT.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("unittest discover -s tests -p 'test_*.py'", ci)
        self.assertIn("compileall", ci)
        self.assertIn("build_wheel", ci)
        self.assertNotIn("HARNESS_E2E", ci)  # E2E real não entra na aprovação offline
        self.assertNotIn("secrets.", ci)
        self.assertIn("contents: read", ci)

    def test_no_secret_material_in_repository_tree(self):
        pattern = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})")
        for path in list((ROOT / "src").rglob("*.py")) + list((ROOT / "docs").rglob("*.md")) + \
                list((ROOT / "examples").rglob("*")):
            if path.is_file():
                self.assertIsNone(pattern.search(path.read_text(encoding="utf-8", errors="replace")), path)


if __name__ == "__main__":
    unittest.main()
