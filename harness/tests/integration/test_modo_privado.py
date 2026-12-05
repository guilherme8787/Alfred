"""Integração com o alfred: frontier desligado (modo privado/offline), modelos remotos
fora do fallback local e executáveis configuráveis."""
import dataclasses
import io
import time
import tempfile
import unittest
from pathlib import Path

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, RuntimeEndpoint
from harness.contracts.errors import ErrorCode, HarnessError, HarnessStatus, ResultSource
from harness.contracts.protocols import CancelToken
from harness.contracts.result import ModelDescriptor
from harness.integration.composition import build_dependencies, make_frontier
from harness.orchestration.harness import execute_harness
from harness.runtimes.ollama import is_remote_model
from harness.runtimes.registry import UnifiedModelRegistry
from tests.fixtures.fake_cli import FakeCli
from tests.fixtures.fake_ollama import FakeOllama
from tests.fixtures.wiring import Wired, config


class ModoPrivadoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(root, "claude"), FakeCli(root, "codex")
        self.ollama = FakeOllama(models=("qwen2.5:7b", "deepseek-v4.1-flash:cloud"))

    def tearDown(self):
        self.ollama.close()
        self.tmp.cleanup()

    def test_frontier_none_goes_local_without_sending(self):
        w = Wired(config(self.ollama.url), self.claude.path, self.codex.path)
        w.deps.frontier = None
        self.ollama.enqueue({"text": '{"ok": 1}'})
        r = execute_harness("Gere JSON", "", w.config, w.deps, request_id="p1", cancel_token=CancelToken(),
                            conversation_id="c")
        self.assertEqual((r.status, r.source, r.frontier_attempts, r.local_attempts),
                         (HarnessStatus.SUCCESS, ResultSource.LOCAL_SUBAGENT, 0, 1))
        self.assertEqual(self.claude.calls(), [])
        self.assertEqual(self.ollama.chat_calls()[0]["body"]["model"], "qwen2.5:7b")  # nunca o :cloud
        self.assertEqual(r.errors[0].code, ErrorCode.UNAVAILABLE)

    def test_remote_models_excluded_from_local_fallback(self):
        for name, remote in (("x:cloud", True), ("gpt-oss:120b-cloud", True), ("qwen2.5:7b", False),
                             ("cloudy:7b", False)):
            self.assertEqual(is_remote_model(name), remote, name)
        w = Wired(config(self.ollama.url), self.claude.path, self.codex.path)
        reg = UnifiedModelRegistry([w.ollama], exclude=lambda m: is_remote_model(m.model_id))
        snap = reg.discover(deadline=time.monotonic() + 5)
        self.assertEqual([m.model_id for m in snap.models], ["qwen2.5:7b"])
        self.assertTrue(any("excluído" in d for d in snap.diagnostics))

    def test_cloud_target_must_declare_external_send(self):
        with self.assertRaises(HarnessError) as cm:
            ChoiceTargetConfig("c", "local_runtime", "Cloud", False, endpoint_id="o", model_id="x:cloud")
        self.assertEqual(cm.exception.info.code, ErrorCode.INVALID_CONFIG)
        ChoiceTargetConfig("c", "local_runtime", "Cloud", True, endpoint_id="o", model_id="x:cloud")

    def test_build_dependencies_private_and_executables(self):
        cfg = config(self.ollama.url)
        with tempfile.TemporaryDirectory() as tmp:
            deps = build_dependencies(cfg, Path(tmp), log_stream=io.StringIO(), frontier_enabled=False)
            self.assertIsNone(deps.frontier)
            with self.assertRaises(HarnessError):
                deps.target_router.frontier_factory(cfg.choice_targets[0].cli)
            deps = build_dependencies(cfg, Path(tmp), log_stream=io.StringIO(),
                                      executables={"claude": str(self.claude.path)})
            self.assertEqual(deps.frontier.executable, str(self.claude.path))
            self.assertTrue(any("excluído" in d for d in deps.registry.discover(deadline=time.monotonic() + 5).diagnostics))
            adapter = deps.target_router.frontier_factory(cfg.choice_targets[0].cli, "gpt-6-luna")
            self.assertEqual((type(adapter).__name__, adapter.model), ("CodexCliAdapter", "gpt-6-luna"))


if __name__ == "__main__":
    unittest.main()
