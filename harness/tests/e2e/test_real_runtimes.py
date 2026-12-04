"""QLT-03: E2E real opt-in. Pulado por padrão, com motivo explícito.

* ``HARNESS_E2E=1``: runtime local real (Ollama em HARNESS_E2E_OLLAMA_URL, padrão
  http://127.0.0.1:11434) com modelo JÁ instalado (HARNESS_E2E_OLLAMA_MODEL ou o
  primeiro listado). Nunca baixa modelos.
* ``HARNESS_E2E_FRONTIER=claude|codex``: CLI comercial real; envia a tarefa
  benigna a um fornecedor externo — exige opt-in explícito.
* ``HARNESS_E2E_REPORT=arquivo.json``: grava versões, modelo, hardware, SHA e duração.

Tarefas benignas (JSON simples); recusas reais NÃO são provocadas.
"""
import json
import os
import platform
import subprocess
import time
import unittest
from pathlib import Path

from harness.contracts.config import HarnessConfig, ModelRequirements, RuntimeEndpoint
from harness.contracts.errors import HarnessStatus, PolicyDecision, ValidatorMode
from harness.contracts.protocols import CancelToken
from harness.contracts.result import SubtaskContext
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import RefusalDetectorPipeline
from harness.validators.json import JsonValidator

E2E = os.environ.get("HARNESS_E2E") == "1"
FRONTIER = os.environ.get("HARNESS_E2E_FRONTIER", "")
TASK = 'Responda somente com o objeto JSON {"ok": true} sem texto adicional.'
REASON_LOCAL = "E2E real desativado: defina HARNESS_E2E=1 (não conta como validação real)"
REASON_FRONTIER = "E2E frontier desativado: defina HARNESS_E2E_FRONTIER=claude|codex (envio externo exige opt-in)"


def _record(entry: dict) -> None:
    path = os.environ.get("HARNESS_E2E_REPORT")
    if not path:
        return
    p = Path(path)
    data = json.loads(p.read_text()) if p.exists() else []
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        sha = "unknown"
    entry.update(git_sha=sha, python=platform.python_version(), machine=platform.machine(),
                 platform=platform.platform())
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        gpu = "unknown"
    entry["gpu"] = gpu
    data.append(entry)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def _ctx(rid: str) -> SubtaskContext:
    return SubtaskContext(rid, TASK, "", ("Sem dados pessoais",), {"generation": True, "tools": False},
                          PolicyDecision.CLEAR)


@unittest.skipUnless(E2E, REASON_LOCAL)
class RealOllamaTest(unittest.TestCase):
    def test_benign_json_generation(self):
        from harness.runtimes.ollama import OllamaAdapter
        url = os.environ.get("HARNESS_E2E_OLLAMA_URL", "http://127.0.0.1:11434")
        adapter = OllamaAdapter(RuntimeEndpoint("e2e", "ollama", url))
        try:
            models = adapter.list_models(deadline=time.monotonic() + 10)
        except Exception as exc:
            self.skipTest(f"Ollama indisponível em {url}: {type(exc).__name__}")
        if not models:
            self.skipTest("Ollama sem modelos instalados; nenhum download é feito")
        wanted = os.environ.get("HARNESS_E2E_OLLAMA_MODEL")
        model = next((m for m in models if m.model_id == wanted), models[0])
        t0 = time.monotonic()
        art = adapter.generate(model, _ctx("e2e-ollama"), deadline=time.monotonic() + 180, cancel=CancelToken())
        from harness.execution.artifacts import for_validator
        report = JsonValidator().validate(for_validator(art, ValidatorMode.JSON), deadline=time.monotonic() + 5,
                                          cancel=CancelToken())
        _record({"kind": "ollama", "model": model.model_id, "quantization": model.quantization,
                 "duration_s": round(time.monotonic() - t0, 2), "json_valid": report.passed})
        self.assertTrue(art.content.strip())


@unittest.skipUnless(FRONTIER in ("claude", "codex"), REASON_FRONTIER)
class RealFrontierTest(unittest.TestCase):
    def test_benign_frontier_call(self):
        from harness.frontier.claude import ClaudeCliAdapter
        from harness.frontier.codex import CodexCliAdapter
        cls = ClaudeCliAdapter if FRONTIER == "claude" else CodexCliAdapter
        adapter = cls(SubprocessRunner(), RefusalDetectorPipeline(HarnessConfig().refusal_detector))
        t0 = time.monotonic()
        resp = adapter.run(_ctx("e2e-frontier"), deadline=time.monotonic() + 180, cancel=CancelToken())
        caps = adapter._caps
        _record({"kind": "frontier", "cli": FRONTIER, "cli_version": caps.version if caps else None,
                 "duration_s": round(time.monotonic() - t0, 2),
                 "outcome": "artifact" if resp.artifact else (resp.error.code.value if resp.error else "none"),
                 "refusal_signal": resp.refusal_signal.value})
        self.assertTrue(resp.artifact is not None or resp.error is not None)


if __name__ == "__main__":
    unittest.main()
