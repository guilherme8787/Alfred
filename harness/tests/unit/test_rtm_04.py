"""RTM-04: registro unificado de modelos."""
import unittest
from types import SimpleNamespace

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import ModelRegistry
from harness.contracts.result import ModelDescriptor
from harness.runtimes.registry import ModelOverride, UnifiedModelRegistry


class FakeAdapter:
    def __init__(self, runtime_id, endpoint_id, names=(), error=None):
        self.runtime_id = runtime_id
        self.endpoint = SimpleNamespace(endpoint_id=endpoint_id)
        self.names, self.error = names, error
        self.calls = []

    def list_models(self, *, deadline):
        self.calls.append("list_models")
        if isinstance(self.error, Exception):
            raise self.error
        return [ModelDescriptor(self.runtime_id, self.endpoint.endpoint_id, n) for n in self.names]

    def generate(self, *a, **k):
        self.calls.append("generate")
        raise AssertionError("discovery não gera")

    def pull(self, *a, **k):  # pragma: no cover - não pode ser chamado
        self.calls.append("pull")


class RegistryTest(unittest.TestCase):
    def test_same_name_in_two_runtimes_does_not_collide(self):
        a = FakeAdapter("ollama", "local", ["qwen2.5:7b"])
        b = FakeAdapter("vllm", "gpu", ["qwen2.5:7b"])
        reg = UnifiedModelRegistry([a, b])
        self.assertIsInstance(reg, ModelRegistry)
        models = reg.list_models(deadline=1e9)
        self.assertEqual(sorted(m.key for m in models), ["ollama/local/qwen2.5:7b", "vllm/gpu/qwen2.5:7b"])
        self.assertIs(reg.runtime_for(models[0]), a if models[0].runtime_id == "ollama" else b)
        self.assertIs(reg.runtime_for(models[1]), b if models[1].runtime_id == "vllm" else a)

    def test_offline_runtime_does_not_eliminate_others(self):
        ok = FakeAdapter("ollama", "local", ["m1"])
        down = FakeAdapter("lmstudio", "lms", error=HarnessError.of(ErrorCode.UNAVAILABLE, "connection refused"))
        broken = FakeAdapter("vllm", "v", error=RuntimeError("boom"))
        snap = UnifiedModelRegistry([down, ok, broken]).discover(deadline=1e9)
        self.assertEqual([m.key for m in snap.models], ["ollama/local/m1"])
        self.assertEqual({(e.runtime_id, e.available) for e in snap.endpoints},
                         {("ollama", True), ("lmstudio", False), ("vllm", False)})
        self.assertEqual({e.error.code for e in snap.unavailable}, {ErrorCode.UNAVAILABLE})

    def test_empty_registry_diagnosed(self):
        snap = UnifiedModelRegistry([]).discover(deadline=1e9)
        self.assertTrue(snap.empty)
        self.assertTrue(any("nenhum runtime_endpoint" in d for d in snap.diagnostics))
        snap = UnifiedModelRegistry([FakeAdapter("ollama", "l", [])]).discover(deadline=1e9)
        self.assertTrue(any("nenhum modelo" in d for d in snap.diagnostics))

    def test_known_and_unknown_capabilities(self):
        a = FakeAdapter("ollama", "local", ["m1", "m2"])
        reg = UnifiedModelRegistry([a], overrides={"ollama/local/m1": ModelOverride(("json",), 8192, "q4", 5000)})
        m1, m2 = reg.list_models(deadline=1e9)
        self.assertEqual((m1.capabilities, m1.context_tokens, m1.estimated_memory_mib), (("json",), 8192, 5000))
        self.assertEqual((m2.capabilities, m2.estimated_memory_mib), ((), None))
        self.assertTrue(any("ollama/local/m2: memória estimada desconhecida" in d for d in reg.last_snapshot.diagnostics))

    def test_discovery_without_downloads(self):
        a = FakeAdapter("ollama", "local", ["m1"])
        UnifiedModelRegistry([a]).discover(deadline=1e9)
        self.assertEqual(a.calls, ["list_models"])

    def test_unknown_runtime_and_duplicates(self):
        reg = UnifiedModelRegistry([FakeAdapter("ollama", "local", ["m"])])
        with self.assertRaises(HarnessError) as cm:
            reg.runtime_for(ModelDescriptor("vllm", "x", "m"))
        self.assertEqual(cm.exception.info.code, ErrorCode.MODEL_NOT_FOUND)
        with self.assertRaises(HarnessError):
            UnifiedModelRegistry([FakeAdapter("ollama", "local"), FakeAdapter("ollama", "local")])


if __name__ == "__main__":
    unittest.main()
