"""Casos de borda vindos da revisão adversarial do Codex (gpt-6-luna) que quebravam algo."""
import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from harness.contracts.config import HarnessConfig, RefusalDetectorConfig
from harness.contracts.errors import ErrorCode, HarnessError, HarnessStatus, ResultSource
from harness.contracts.protocols import CancelToken
from harness.contracts.result import HarnessResult
from harness.integration.store import FileChoiceStore, FileIdempotencyStore
from harness.orchestration.harness import execute_harness
from harness.orchestration.retry import IdempotencyRegistry
from tests.fixtures.fake_cli import FakeCli
from tests.fixtures.fake_ollama import FakeOllama
from tests.fixtures.wiring import Wired, config


class IdempotenciaComConteudo(unittest.TestCase):
    persistente = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(root, "claude"), FakeCli(root, "codex")
        self.ollama = FakeOllama()
        self.w = Wired(config(self.ollama.url), self.claude.path, self.codex.path)
        if self.persistente:
            self.w.deps.idempotency = FileIdempotencyStore(root / "st")

    def tearDown(self):
        self.ollama.close()
        self.tmp.cleanup()

    def run_(self, tarefa, rid="r1", conversa="c1"):
        return execute_harness(tarefa, "", self.w.config, self.w.deps, request_id=rid, cancel_token=CancelToken(),
                               conversation_id=conversa)

    def test_caso1_mesmo_id_outra_tarefa_conflita(self):
        self.claude.queue({"kind": "ok", "text": '{"a": 1}'}, {"kind": "ok", "text": '{"b": 2}'})
        a = self.run_("tarefa A")
        b = self.run_("tarefa B")
        self.assertEqual((b.status, b.errors[0].code), (HarnessStatus.FAILED, ErrorCode.IDEMPOTENCY_CONFLICT))
        self.assertIsNone(b.output)
        self.assertEqual(len(self.claude.calls()), 1)
        self.assertEqual(self.run_("tarefa A").to_dict(), a.to_dict())  # o original continua valendo

    def test_caso4_mesmo_id_outra_conversa_conflita(self):
        self.claude.queue({"kind": "ok", "text": "{}"})
        self.run_("tarefa A", conversa="c1")
        r = self.run_("tarefa A", conversa="c2")
        self.assertEqual(r.errors[0].code, ErrorCode.IDEMPOTENCY_CONFLICT)
        self.assertEqual(len(self.claude.calls()), 1)

    def test_caso3_concorrentes_mesmo_id_corpos_diferentes(self):
        self.claude.queue({"kind": "sleep", "seconds": 0.5}, {"kind": "ok", "text": "{}"})
        self.ollama.enqueue({"text": "{}"})
        saida = []
        ts = [threading.Thread(target=lambda t=t: saida.append(self.run_(t))) for t in ("A", "B")]
        [t.start() for t in ts]
        [t.join(20) for t in ts]
        conflitos = [r for r in saida if r.errors and r.errors[0].code is ErrorCode.IDEMPOTENCY_CONFLICT]
        self.assertEqual(len(conflitos), 1)
        self.assertEqual(len(self.claude.calls()), 1)


class IdempotenciaPersistente(IdempotenciaComConteudo):
    persistente = True

    def test_arquivo_antigo_sem_fingerprint_continua_legivel(self):
        st = Path(self.tmp.name) / "legado"
        store = FileIdempotencyStore(st)
        antigo = HarnessResult("r9", HarnessStatus.FAILED, ResultSource.NONE)
        from harness.integration.store import _key
        (st / "results" / f"{_key('req:r9')}.json").write_text(json.dumps(antigo.to_dict()))
        self.assertEqual(store.run_once("req:r9", lambda: None, fingerprint="sha256:x"), antigo)


class Permissoes(unittest.TestCase):
    def test_caso12_subpastas_preexistentes_ficam_0700(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sub in ("choices", "results", "budgets"):
                os.makedirs(Path(tmp) / sub, mode=0o755)
                os.chmod(Path(tmp) / sub, 0o755)
            FileChoiceStore(Path(tmp))
            FileIdempotencyStore(Path(tmp))
            from harness.integration.store import FileBudgetLedger
            FileBudgetLedger(Path(tmp))
            for sub in ("choices", "results", "budgets"):
                self.assertEqual(stat.S_IMODE(os.stat(Path(tmp) / sub).st_mode), 0o700, sub)


class ClassificadorLocal(unittest.TestCase):
    def test_caso11_classificador_remoto_recusado_em_qualquer_modo(self):
        for modelo in ("deepseek-v4.1-flash:cloud", "gpt-oss:120b-cloud"):
            with self.assertRaises(HarnessError) as cm:
                RefusalDetectorConfig(model_id=modelo, endpoint_id="ollama-local")
            self.assertEqual(cm.exception.info.code, ErrorCode.INVALID_CONFIG)
        RefusalDetectorConfig(model_id="qwen2.5:1.5b", endpoint_id="ollama-local")


class RegistroEmMemoria(unittest.TestCase):
    def test_fingerprint_none_mantem_compatibilidade(self):
        reg = IdempotencyRegistry()
        r = HarnessResult("k", HarnessStatus.FAILED, ResultSource.NONE)
        self.assertIs(reg.run_once("k", lambda: r), r)
        self.assertIs(reg.run_once("k", lambda: None, fingerprint="sha256:y"), r)  # sem fp registrado: sem conflito


if __name__ == "__main__":
    unittest.main()
