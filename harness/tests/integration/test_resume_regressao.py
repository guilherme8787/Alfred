"""Regressão (L3): escolha inválida não pode ficar memorizada e bloquear a válida.

Comportamento definido na Fase 0:
* inválida (destino desconhecido, action inválida para o destino...) -> erro, NADA memorizado;
* válida idêntica repetida -> mesmo resultado (idempotente), nenhuma chamada nova;
* válida DIFERENTE depois de uma válida já registrada -> choice_consumed (409 na rota),
  nenhuma chamada nova; o resultado original continua o da primeira escolha;
* confirmações concorrentes diferentes -> exatamente uma executa; a outra recebe choice_consumed.
"""
import tempfile
import threading
import unittest
from pathlib import Path

from harness.contracts.errors import ChoiceAction, ErrorCode, HarnessStatus
from harness.contracts.protocols import CancelToken
from harness.contracts.result import UserChoice
from harness.integration.store import FileChoiceStore, FileIdempotencyStore
from harness.orchestration.harness import execute_harness, resume_with_choice
from tests.fixtures.fake_cli import FakeCli
from tests.fixtures.fake_ollama import FakeOllama
from tests.fixtures.wiring import Wired, config


class ResumeRegressao(unittest.TestCase):
    persistente = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(root, "claude"), FakeCli(root, "codex")
        self.ollama = FakeOllama()
        self.w = Wired(config(self.ollama.url), self.claude.path, self.codex.path)
        if self.persistente:
            self.w.deps.choice_store = self.w.store = FileChoiceStore(root / "st")
            self.w.deps.idempotency = FileIdempotencyStore(root / "st")
        self.claude.queue({"kind": "hard_refusal"})
        self.res = execute_harness("pergunta", "", self.w.config, self.w.deps, request_id="r1",
                                   cancel_token=CancelToken(), conversation_id="c", actor_id="u1")
        self.assertEqual(self.res.status, HarnessStatus.AWAITING_USER_CHOICE)
        self.cid = self.res.user_choice_request.choice_id

    def tearDown(self):
        self.ollama.close()
        self.tmp.cleanup()

    def escolher(self, acao=ChoiceAction.CONSULT_OTHER, alvo="codex", ator="u1"):
        return resume_with_choice(UserChoice(self.cid, ator, acao, alvo if acao is ChoiceAction.CONSULT_OTHER
                                             else None, self.w.clock.now()), self.w.deps)

    def test_invalida_depois_valida_funciona(self):
        self.assertEqual(self.escolher(alvo="nao-existe").errors[0].code, ErrorCode.CHOICE_TARGET_UNKNOWN)
        self.assertEqual(self.escolher(ator="intruso").errors[0].code, ErrorCode.CHOICE_UNAUTHORIZED)
        self.codex.queue({"kind": "ok", "text": '{"ok": 1}'})
        valida = self.escolher()
        self.assertEqual(valida.status, HarnessStatus.SUCCESS)
        self.assertEqual(len(self.codex.calls()), 1)

    def test_valida_repetida_idempotente(self):
        self.codex.queue({"kind": "ok", "text": '{"ok": 1}'}, {"kind": "ok", "text": '{"ok": 2}'})
        a, b = self.escolher(), self.escolher()
        self.assertEqual(a.to_dict(), b.to_dict())
        self.assertEqual(len(self.codex.calls()), 1)

    def test_valida_diferente_depois_de_valida(self):
        self.codex.queue({"kind": "ok", "text": '{"ok": 1}'})
        primeira = self.escolher()
        for outra in (dict(alvo="ollama-qwen"), dict(acao=ChoiceAction.STOP)):
            r = self.escolher(**outra)
            self.assertEqual(r.status, HarnessStatus.FAILED)
            self.assertEqual(r.errors[0].code, ErrorCode.CHOICE_CONSUMED)
        self.assertEqual(self.ollama.chat_calls(), [])
        self.assertEqual(len(self.codex.calls()), 1)
        self.assertEqual(self.escolher().to_dict(), primeira.to_dict())  # a original continua respondendo

    def test_concorrentes_diferentes(self):
        self.codex.queue({"kind": "sleep", "seconds": 0.5}, {"kind": "ok", "text": "{}"})
        self.ollama.enqueue({"text": "{}"})
        saida = {}
        ts = [threading.Thread(target=lambda k=k, kw=kw: saida.__setitem__(k, self.escolher(**kw)))
              for k, kw in (("codex", {}), ("local", {"alvo": "ollama-qwen"}))]
        [t.start() for t in ts]
        [t.join(20) for t in ts]
        consumidos = [k for k, r in saida.items() if r.errors and r.errors[0].code is ErrorCode.CHOICE_CONSUMED]
        self.assertEqual(len(consumidos), 1)
        self.assertEqual(len(self.codex.calls()) + len(self.ollama.chat_calls()), 1)


class ResumeRegressaoPersistente(ResumeRegressao):
    persistente = True


if __name__ == "__main__":
    unittest.main()
