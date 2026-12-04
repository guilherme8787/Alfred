"""FND-01: estrutura, descoberta unittest e empacotamento sem segredos."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"


def _clean_env(**extra):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(extra)
    return env


class SentinelDiscoveryTest(unittest.TestCase):
    """Teste sentinela: sua descoberta prova o layout de testes."""

    def test_sentinel(self):
        self.assertTrue(True)


class PackageLayoutTest(unittest.TestCase):
    def test_import_in_clean_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(
                [sys.executable, "-c", "import harness,sys;print(harness.__version__);"
                 "print(sorted(m for m in sys.modules if m.startswith('harness')))"],
                cwd=tmp, env=_clean_env(PYTHONPATH=str(SRC)), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "0.1.0")
        # O inicializador não importa subpacotes ainda inexistentes.
        self.assertEqual(lines[1], "['harness']")

    def test_import_fails_without_src_on_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-I", "-c", "import harness"], cwd=tmp,
                               env=_clean_env(), capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0, "pacote não deve depender de caminho implícito")

    def test_src_layout_and_python_requirement(self):
        text = (ROOT / "pyproject.toml").read_text()
        self.assertIn('requires-python = ">=3.10"', text)
        self.assertIn('where = ["src"]', text)
        self.assertTrue((SRC / "harness" / "__init__.py").is_file())
        self.assertFalse((ROOT / "harness").exists(), "pacote deve ficar em src/")
        for d in ("unit", "contracts", "integration", "e2e"):
            self.assertTrue((ROOT / "tests" / d / "__init__.py").is_file(), d)

    def test_gitignore_covers_build_outputs(self):
        entries = (ROOT / ".gitignore").read_text().split()
        for entry in ("__pycache__/", "*.pyc", "venv/", "dist/", "build/"):
            self.assertIn(entry, entries)

    def test_discover_sentinel(self):
        r = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_fnd_01.py",
             "-k", "SentinelDiscoveryTest", "-v"],
            cwd=ROOT, env=_clean_env(PYTHONPATH=str(SRC)), capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("test_sentinel", r.stderr)
        self.assertRegex(r.stderr, r"Ran [1-9][0-9]* test")


class WheelBuildTest(unittest.TestCase):
    def setUp(self):
        try:
            import setuptools  # noqa: F401
        except ImportError:  # pragma: no cover - depende do ambiente
            self.skipTest("setuptools indisponível; build não verificado neste ambiente")

    def test_build_wheel_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            shutil.copytree(ROOT, project, ignore=shutil.ignore_patterns(
                "__pycache__", "build", "dist", "*.egg-info", "venv", ".venv"))
            # Canários: arquivos sensíveis no diretório não podem entrar na wheel.
            (project / ".env").write_text("API_KEY=canary-secret-fnd01\n")
            (project / "src" / "harness" / "secret.pem").write_text("-----BEGIN PRIVATE KEY-----\n")
            out = Path(tmp) / "out"
            r = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", "--no-build-isolation", "--no-deps",
                 "--no-index", "-w", str(out), str(project)],
                cwd=tmp, env=_clean_env(HOME=tmp, PIP_NO_INPUT="1"), capture_output=True,
                text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
            wheels = list(out.glob("alfred_harness-0.1.0-*.whl"))
            self.assertEqual(len(wheels), 1)
            with zipfile.ZipFile(wheels[0]) as zf:
                names = zf.namelist()
                blob = b"".join(zf.read(n) for n in names)
        self.assertIn("harness/__init__.py", names)
        self.assertFalse([n for n in names if n.endswith((".pem", ".env")) or "/tests/" in n], names)
        self.assertNotIn(b"canary-secret-fnd01", blob)
        self.assertNotIn(b"PRIVATE KEY", blob)


if __name__ == "__main__":
    unittest.main()
