#!/usr/bin/env python3
# teste_chaves.py — alfred 1.3 + rotas do harness: com ALFRED_TOKEN toda rota
# (menos /healthz) pede o token, e chave de API de provedor nunca aparece em
# resposta, erro HTTP, /healthz ou log.
import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "backend"))
import alfred  # noqa: E402
from teste_harness_http import BaseHarness  # noqa: E402

TOKEN = "tok-cliente-0123456789"
CANARIO = "sk-canario-provedor-ABCDEF0123456789"
ESCOLHA = "/v1/harness/escolhas/ch-0123456789abcdef"

ROTAS = [
    ("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "oi"}]}),
    ("POST", "/run", {"prompt": "oi"}),
    ("POST", "/v1/harness/run", {"request_id": "k1", "subtask": "oi"}),
    ("POST", ESCOLHA, {"action": "stop"}),
    ("GET", ESCOLHA, None),
    ("DELETE", ESCOLHA, None),
    ("GET", "/jobs/abc", None),
    ("DELETE", "/jobs/abc", None),
    ("GET", "/v1/models", None),
    ("GET", "/v1/historico", None),
    ("GET", "/v1/conversas", None),
    ("DELETE", "/v1/conversas/abc", None),
    ("GET", "/v1/harness/provedores", None),
    ("GET", "/v1/harness/reservas", None),
    ("GET", "/v1/harness/orcamento?conversa=x", None),
    ("GET", "/v1/harness/decisoes", None),
    ("GET", "/v1/harness/telemetria", None),
]


class Chaves(BaseHarness):
    def setUp(self):
        self.logs = []
        original = alfred.log
        alfred.log = lambda *a: self.logs.append(" ".join(map(str, a)))
        self.addCleanup(lambda: setattr(alfred, "log", original))

    def test_toda_rota_pede_token(self):
        self.sobe(token=TOKEN)
        self.claude.queue(*[{"kind": "ok", "text": "{}"}] * 5)
        for metodo, rota, doc in ROTAS:
            for cab in ({}, {"Authorization": "Bearer errado"}, {"X-Token": "errado"},
                        {"Authorization": "Bearer " + TOKEN[:-1]}):
                st, corpo, _ = self.pedir(metodo, rota, doc, cab)
                self.assertEqual(st, 401, (metodo, rota, cab))
                self.assertEqual(corpo["error"]["type"], "authentication_error")
            st, _, _ = self.pedir(metodo, rota, doc, {"Authorization": "Bearer " + TOKEN})
            self.assertNotEqual(st, 401, (metodo, rota))
            st, _, _ = self.pedir(metodo, rota, doc, {"X-Token": TOKEN})
            self.assertNotEqual(st, 401, (metodo, rota))
        st, saude, _ = self.pedir("GET", "/healthz")
        self.assertEqual(st, 200)  # health check continua aberto...
        self.assertEqual(set(saude), {"ok", "servico", "versao"})  # ...mas sem metadados do dono
        st, completo, _ = self.pedir("GET", "/healthz", cabecalhos={"Authorization": "Bearer " + TOKEN})
        self.assertIn("chaves_api", completo)
        blob = json.dumps(saude) + "\n".join(self.logs)
        self.assertNotIn(TOKEN, blob)

    def test_chave_de_provedor_nunca_vaza(self):
        self.sobe("--openai-url", "http://127.0.0.1:9", "--anthropic-url", "http://127.0.0.1:9")
        cfg = alfred.Handler.cfg
        cfg.chaves = {"openai": CANARIO, "anthropic": CANARIO, "openrouter": CANARIO}
        respostas = []
        for modelo in ("GPT-6.2-Sol", "claude-opus-5-5", "openrouter:meta/llama-4"):
            st, corpo, _ = self.pedir("POST", "/v1/chat/completions",
                                      {"model": modelo, "api": True,
                                       "messages": [{"role": "user", "content": "oi"}]})
            respostas.append(json.dumps(corpo))
            self.assertGreaterEqual(st, 400)
        st, saude, _ = self.pedir("GET", "/healthz")
        self.assertEqual(saude["chaves_api"], {"anthropic": True, "openai": True, "openrouter": True})
        self.claude.queue({"kind": "ok", "text": "{}"})
        respostas.append(json.dumps(self.run_(rid="k2")[1]))
        blob = "\n".join(respostas) + json.dumps(saude) + "\n".join(self.logs)
        self.assertNotIn(CANARIO, blob)
        # e a chave não chega ao ambiente dos CLIs que o harness abre
        self.assertNotIn(CANARIO, json.dumps(self.claude.calls()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
