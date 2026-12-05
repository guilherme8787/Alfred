#!/usr/bin/env python3
# teste_app.py — testes funcionais do backend do app (T1, T2, T4, T6, T7), com provedores falsos.
import json
import os
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teste_alfred  # noqa: E402,F401  (ambiente isolado)
import alfred  # noqa: E402
from teste_harness_http import BaseHarness, config_harness  # noqa: E402


class T1Preset(BaseHarness):
    def test_preset_na_impressao_digital(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        st, _, _ = self.run_(rid="p1", preset="rapido")
        self.assertEqual(st, 200)
        st, doc, _ = self.run_(rid="p1", preset="json-estrito")  # mesmo id e texto, outro preset
        self.assertEqual((st, doc["error"]["code"]), (409, "idempotency_conflict"))
        st, doc, _ = self.run_(rid="p1", preset="rapido")  # replay idêntico
        self.assertEqual((st, doc["preset"]), (200, "rapido"))
        self.assertEqual(len(self.claude.calls()), 1)

    def test_preset_nao_afrouxa(self):
        self.sobe(max_calls=3)
        h = self.ponte.harness_http()
        from alfred_config import aplicar_preset
        cfg, frontier = aplicar_preset(h.config, {"id": "x", "nome": "X", "max_calls": 50, "max_retries": 9,
                                                  "constraints_extra": ["extra"]}, "normal")
        self.assertEqual((cfg.max_calls, cfg.max_retries), (3, 0))  # limites só diminuem
        self.assertEqual(cfg.constraints[-1], "extra")
        self.assertEqual(cfg.permissions, h.config.permissions)
        self.assertTrue(frontier)
        cfg, frontier = aplicar_preset(h.config, h.preset("privado"), "normal")
        self.assertFalse(frontier)
        self.assertTrue(all(not t.external_send for t in cfg.choice_targets))
        for ruim in ({"id": "a", "nome": "A", "permissions": {"tools": True}},
                     {"id": "b", "nome": "B", "frontier": True},
                     {"id": "c", "nome": "C", "rede": True}):
            st, doc, _ = self.pedir("PUT", "/v1/config", {"presets": [ruim]})
            self.assertEqual(st, 400, ruim)
        # preset privado: nenhuma chamada ao CLI
        self.ollama.enqueue({"text": "{}"})
        st, doc, _ = self.run_(rid="p2", preset="privado")
        self.assertEqual((st, doc["result"]["frontier_attempts"]), (200, 0))
        self.assertEqual(self.claude.calls(), [])


class T2JsonEstrito(BaseHarness):
    def test_reparo_local_com_tentativas(self):
        self.sobe(max_retries=2)
        self.claude.queue({"kind": "ok", "text": "isto não é json"})
        self.ollama.enqueue({"text": '{"ok": true}'})
        st, doc, _ = self.run_(rid="j1", preset="json-estrito")
        self.assertEqual((st, doc["status"], doc["result"]["source"]), (200, "success", "local_subagent"))
        tent = doc["result"]["attempt_log"]
        self.assertEqual([(t["source"], t["outcome"]) for t in tent],
                         [("frontier_cli", "rejected"), ("local_subagent", "validated")])
        self.assertTrue(tent[0]["validation_errors"])
        self.assertEqual(len(self.claude.calls()), 1)  # o frontier não é rechamado
        info = {p["id"]: p for p in self.pedir("GET", "/v1/harness/presets")[1]["data"]}
        self.assertTrue(info["json-estrito"]["depende_reparo_local"])
        self.ollama.models = []
        info = {p["id"]: p for p in self.pedir("GET", "/v1/harness/presets")[1]["data"]}
        self.assertIn("não há modelo local", info["json-estrito"]["aviso"])


class T4Orcamento(BaseHarness):
    def test_diario_e_conversa_bloqueiam_sem_enviar(self):
        self.sobe(max_calls=1)
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        self.assertEqual(self.run_(rid="c1", conversation_id="conv")[0], 200)
        st, doc, _ = self.run_(rid="c2", conversation_id="conv")  # conversa esgotada
        self.assertEqual((st, doc["error"]["code"]), (429, "budget_exhausted"))
        st, _, _ = self.pedir("PUT", "/v1/config", {"app": {"orcamento_diario_chamadas": 1}})
        self.assertEqual(st, 200)
        st, doc, _ = self.run_(rid="c3", conversation_id="outra")  # dia esgotado (1 chamada já feita)
        self.assertEqual((st, doc["error"]["type"]), (429, "insufficient_quota"))
        self.assertEqual(len(self.claude.calls()), 1)


class T6Job(BaseHarness):
    def test_listar_fase_cancelar_reabrir(self):
        self.sobe("--timeout", "1")
        self.claude.queue({"kind": "sleep", "seconds": 4})
        self.ollama.enqueue({"kind": "sleep", "seconds": 3}, {"text": "{}"})
        st, t, _ = self.run_(rid="longo", agendar=True)
        self.assertEqual((st, t["object"], t["request_id"]), (202, "alfred.job", "longo"))
        st, lista, _ = self.pedir("GET", "/v1/jobs")
        self.assertEqual([j["id"] for j in lista["data"]], [t["id"]])
        fase = None
        for _ in range(30):
            st, j, _ = self.pedir("GET", t["consultar_em"])
            fase = j.get("fase") or fase
            if fase:
                break
            time.sleep(0.1)
        self.assertIsNotNone(fase)
        st, c, _ = self.pedir("DELETE", t["consultar_em"])
        self.assertEqual(c["status"], "cancelado")
        for _ in range(100):
            st, fim, _ = self.pedir("GET", "/v1/harness/run/longo")
            if st != 202:
                break
            time.sleep(0.1)
        self.assertEqual((st, fim["error"]["code"]), (409, "cancelled"))
        self.assertEqual(self.pedir("GET", "/v1/harness/run/nao-existe")[0], 404)
        self.claude.queue({"kind": "ok", "text": "{}"})
        self.run_(rid="curto")
        st, r, _ = self.pedir("GET", "/v1/harness/run/curto")
        self.assertEqual((st, r["status"], r["request_id"]), (200, "success", "curto"))


class T7Config(BaseHarness):
    def test_put_invalido_nao_grava_e_modo_reinicia(self):
        self.sobe()
        pasta = Path(self.tmp.name) / "config"
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "turbo"}})
        self.assertEqual(st, 400)
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "privado"},
                                                      "harness": {"schema_version": 2, "max_calls": -1}})
        self.assertEqual(st, 400)
        self.assertFalse((pasta / "app.json").exists())  # tudo ou nada: nada gravado
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"orcamento_diario_usd": 2.5}})
        self.assertEqual((st, doc["reiniciar"]), (200, False))
        st, doc, _ = self.pedir("PUT", "/v1/config", {"app": {"modo": "privado"}})
        self.assertEqual((st, doc["reiniciar"]), (200, True))
        self.assertEqual(json.loads((pasta / "app.json").read_text())["modo"], "privado")
        self.assertEqual(oct((pasta / "app.json").stat().st_mode & 0o777), "0o600")
        # "reinício do sidecar": novo processo lê o modo gravado
        cfg = alfred.flags(["--config-dir", str(pasta), "--claude", str(self.claude.path), "--db", self.db,
                            "--harness-config", str(Path(self.tmp.name) / "harness.json"),
                            "--harness-estado", str(Path(self.tmp.name) / "estado")])
        self.assertEqual(cfg.modo, "privado")
        efetiva = self.pedir("GET", "/v1/config")[1]
        self.assertEqual(efetiva["app"]["orcamento_diario_usd"], 2.5)
        self.assertFalse(efetiva["token_configurado"])
        self.assertFalse([k for k in efetiva if "token" in k and k != "token_configurado"])
        st, p, _ = self.pedir("POST", "/v1/config/perfis/trabalho", {"acao": "salvar"})
        self.assertEqual((st, self.pedir("GET", "/v1/config/perfis")[1]["data"]), (200, ["trabalho"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
