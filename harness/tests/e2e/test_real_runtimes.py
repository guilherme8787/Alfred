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
FRONTIERS = [f.strip() for f in os.environ.get("HARNESS_E2E_FRONTIER", "").split(",") if f.strip()]
FRONTIER = FRONTIERS[0] if FRONTIERS else ""
SANDBOX = os.environ.get("HARNESS_E2E_SANDBOX") == "1"
SANDBOX_IMAGE = os.environ.get("HARNESS_E2E_SANDBOX_IMAGE", "alpine:3.21")
TASK = 'Responda somente com o objeto JSON {"ok": true} sem texto adicional.'
REASON_LOCAL = "E2E real desativado: defina HARNESS_E2E=1 (não conta como validação real)"
REASON_FRONTIER = ("E2E frontier desativado: defina HARNESS_E2E_FRONTIER=claude,codex "
                   "(envio externo exige opt-in)")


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


@unittest.skipUnless(set(FRONTIERS) & {"claude", "codex"}, REASON_FRONTIER)
class RealFrontierTest(unittest.TestCase):
    """Uma chamada real por CLI pedido (consome cota; teto definido pelo operador)."""

    def _call(self, cli):
        from harness.frontier.claude import ClaudeCliAdapter
        from harness.frontier.codex import CodexCliAdapter
        cls = ClaudeCliAdapter if cli == "claude" else CodexCliAdapter
        model = os.environ.get(f"HARNESS_E2E_{cli.upper()}_MODEL") or None
        adapter = cls(SubprocessRunner(), RefusalDetectorPipeline(HarnessConfig().refusal_detector), model=model)
        t0 = time.monotonic()
        resp = adapter.run(_ctx("e2e-" + cli), deadline=time.monotonic() + 240, cancel=CancelToken())
        caps = adapter._caps
        _record({"kind": "frontier", "chamada_real": True, "cli": cli, "model": model,
                 "cli_version": caps.version if caps else None, "duration_s": round(time.monotonic() - t0, 2),
                 "outcome": "artifact" if resp.artifact else (resp.error.code.value if resp.error else "none"),
                 "refusal_signal": resp.refusal_signal.value, "cost_usd": resp.cost_usd})
        return resp

    def test_claude(self):
        if "claude" not in FRONTIERS:
            self.skipTest("claude não pedido em HARNESS_E2E_FRONTIER")
        resp = self._call("claude")
        self.assertIsNotNone(resp.artifact, resp.error)

    def test_codex(self):
        if "codex" not in FRONTIERS:
            self.skipTest("codex não pedido em HARNESS_E2E_FRONTIER")
        resp = self._call("codex")
        self.assertIsNotNone(resp.artifact, resp.error)
        self.assertIsNone(resp.cost_usd)  # o Codex não informa custo: desconhecido, nunca zero


def _http_ok(url: str) -> str:
    """'' se responde; senão o motivo detectado."""
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return "" if r.status == 200 else f"{url} respondeu {r.status}"
    except Exception as exc:  # noqa: BLE001
        return f"{url} sem resposta ({type(exc).__name__})"


def _openai_runtime(kind: str, url: str, how: str):
    reason = _http_ok(url + "/v1/models")
    if reason:
        return None, f"{kind} indisponível: {reason}. Sugestão (não executada): {how}"
    return url, ""


class RealOpenAICompatibleTest(unittest.TestCase):
    """LM Studio e vLLM reais, só se já estiverem rodando (nada é instalado)."""

    def _run(self, runtime: str, url: str, how: str):
        if not E2E:
            self.skipTest(REASON_LOCAL)
        base, reason = _openai_runtime(runtime, url, how)
        if base is None:
            _record({"kind": runtime, "skip": reason})
            self.skipTest(reason)
        from harness.runtimes.lmstudio import LMStudioAdapter
        from harness.runtimes.vllm import VLLMAdapter
        cls = LMStudioAdapter if runtime == "lmstudio" else VLLMAdapter
        adapter = cls(RuntimeEndpoint("e2e", runtime, base))
        models = adapter.list_models(deadline=time.monotonic() + 10)
        if not models:
            self.skipTest(f"{runtime} sem modelos carregados")
        art = adapter.generate(models[0], _ctx("e2e-" + runtime), deadline=time.monotonic() + 180,
                               cancel=CancelToken())
        _record({"kind": runtime, "model": models[0].model_id, "ok": bool(art.content.strip())})
        self.assertTrue(art.content.strip())

    def test_lmstudio(self):
        self._run("lmstudio", os.environ.get("HARNESS_E2E_LMSTUDIO_URL", "http://127.0.0.1:1234"),
                  "instale o LM Studio, carregue um modelo e rode `lms server start`")

    def test_vllm(self):
        self._run("vllm", os.environ.get("HARNESS_E2E_VLLM_URL", "http://127.0.0.1:8000"),
                  "`pip install vllm` e `vllm serve <modelo>` (exige GPU compatível)")


def _sandbox_engine() -> tuple:
    import shutil
    for engine in ("podman", "docker"):
        if shutil.which(engine):
            r = subprocess.run([engine, "image", "inspect", SANDBOX_IMAGE], capture_output=True, timeout=20)
            if r.returncode == 0:
                return engine, ""
            return None, (f"{engine} presente, mas a imagem {SANDBOX_IMAGE} não está baixada. "
                          f"Sugestão (não executada): {engine} pull {SANDBOX_IMAGE}")
    return None, "nem podman nem docker instalados. Sugestão (não executada): instale podman (rootless)"


@unittest.skipUnless(SANDBOX, "sandbox real desativado: defina HARNESS_E2E_SANDBOX=1")
class RealSandboxTest(unittest.TestCase):
    """Container real: rede desligada, sem privilégio, sem socket e timeout que mata o container."""

    @classmethod
    def setUpClass(cls):
        cls.engine, reason = _sandbox_engine()
        if cls.engine is None:
            raise unittest.SkipTest(reason)
        from harness.execution.isolation import ContainerSandbox, ExecutionLimits
        cls.sb = ContainerSandbox(SANDBOX_IMAGE, engine=cls.engine, limits=ExecutionLimits(timeout_s=20))
        cls.fast = ContainerSandbox(SANDBOX_IMAGE, engine=cls.engine, limits=ExecutionLimits(timeout_s=2))

    def sh(self, script, sb=None, files=None):
        return (sb or self.sb).run(["sh", "-c", script], files or {}, deadline=time.monotonic() + 30,
                                   cancel=CancelToken())

    def running(self):
        r = subprocess.run([self.engine, "ps", "-q", "--filter", "label=harness.sandbox=1"],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.split()

    def test_network_off(self):
        r = self.sh("ls /sys/class/net; (wget -T 3 -q -O- http://1.1.1.1 >/dev/null 2>&1 && echo REDE) || echo SEMREDE")
        self.assertEqual(r.exit_code, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["lo", "SEMREDE"])
        _record({"kind": "sandbox", "engine": self.engine, "image": SANDBOX_IMAGE, "check": "rede", "ok": True})

    def test_no_privilege_no_socket_readonly(self):
        r = self.sh("grep CapEff /proc/self/status; id -u; (touch /x 2>/dev/null && echo RW) || echo RO; "
                    "(ls /var/run/docker.sock /run/podman/podman.sock 2>/dev/null && echo SOCK) || echo SEMSOCK; "
                    "cat /work/entrada.txt", files={"entrada.txt": b"dado"})
        out = r.stdout.split()
        self.assertEqual(out[:2], ["CapEff:", "0000000000000000"])
        self.assertNotEqual(out[2], "0")  # nunca root dentro do container
        self.assertEqual(out[3:], ["RO", "SEMSOCK", "dado"])
        _record({"kind": "sandbox", "engine": self.engine, "check": "privilegio/socket/ro", "ok": True})

    def test_timeout_kills_container(self):
        t0 = time.monotonic()
        r = self.sh("sleep 60", sb=self.fast)
        self.assertTrue(r.timed_out)
        self.assertLess(time.monotonic() - t0, 15)
        time.sleep(1)
        self.assertEqual(self.running(), [])  # nenhum container sobrou rodando
        _record({"kind": "sandbox", "engine": self.engine, "check": "timeout", "ok": True})


if __name__ == "__main__":
    unittest.main()
