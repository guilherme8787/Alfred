"""2.3.1: modelo de embedding nunca entra como modelo de conversa (nem por nome, nem por família)."""
import time
import unittest

from harness.runtimes.ollama import is_embedding_model, is_remote_model
from harness.runtimes.registry import UnifiedModelRegistry
from tests.fixtures.fake_ollama import FakeOllama
from tests.fixtures.wiring import Wired, config


class EmbeddingForaDaConversaTest(unittest.TestCase):
    def test_embedding_por_nome_e_familia(self):
        self.assertTrue(is_embedding_model("nomic-embed-text:latest"))
        self.assertTrue(is_embedding_model("all-minilm:latest", {"family": "bert", "families": ["bert"]}))
        self.assertTrue(is_embedding_model("x:latest", {"family": "llama", "families": ["nomic-bert"]}))
        self.assertFalse(is_embedding_model("ministral-3:latest", {"family": "mistral3"}))
        self.assertFalse(is_embedding_model("dolphin-mistral:latest", {"family": "llama", "families": None}))

    def test_registry_lista_so_modelos_de_conversa(self):
        ollama = FakeOllama(models=("nomic-embed-text:latest", "qwen2.5:7b", "deepseek-v4.1-flash:cloud"))
        try:
            w = Wired(config(ollama.url), None, None)
            reg = UnifiedModelRegistry([w.ollama], exclude=lambda m: is_remote_model(m.model_id))
            snap = reg.discover(deadline=time.monotonic() + 5)
            self.assertEqual([m.model_id for m in snap.models], ["qwen2.5:7b"])
        finally:
            ollama.close()


if __name__ == "__main__":
    unittest.main()
