#!/usr/bin/env python3
# teste_harness_http.py — as rotas /v1/harness/* do alfred, de ponta a ponta,
# sem gastar chamada de IA: o claude e o codex são scripts falsos, o Ollama é um
# servidor falso em loopback e o hardware é fixo (nada de nvidia-smi).
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "backend"))
sys.path.insert(0, os.path.join(AQUI, "..", "harness"))
sys.path.insert(0, os.path.join(AQUI, "..", "harness", "src"))
os.environ.setdefault("ALFRED_OLLAMA", "http://127.0.0.1:9")
os.environ.setdefault("ALFRED_CONFIG_DIR", tempfile.mkdtemp(prefix="teste-harness-config-"))
import alfred  # noqa: E402
from harness.hardware.cache import CachedHardwareProvider  # noqa: E402
from tests.fixtures.fake_cli import FakeCli  # noqa: E402
from tests.fixtures.fake_ollama import FakeOllama  # noqa: E402
from tests.fixtures.wiring import FixedHardware  # noqa: E402


def config_harness(ollama_url, **over):
    cfg = {
        "schema_version": 2, "cli": "claude", "validator_mode": "json", "timeout_s": 10, "total_budget_s": 60,
        "max_calls": 8, "max_retries": 0, "constraints": ["Responder em português"],
        "runtime_endpoints": [{"endpoint_id": "ollama-local", "runtime": "ollama", "base_url": ollama_url,
                               "api_key_env": None, "models": []}],
        "model_requirements": {"context_tokens": None, "capabilities": [], "quantization": None,
                               "estimated_memory_mib": 4000},
        "resources": {"memory_margin_mib": 500, "kv_cache_mib_per_1k_tokens": 50.0, "reservation_ttl_s": 60,
                      "inventory_ttl_s": 30, "allow_cpu": False},
        "choice_targets": [
            {"target_id": "codex", "kind": "frontier_cli", "label": "Codex CLI", "external_send": True,
             "cli": "codex", "endpoint_id": None, "model_id": None, "cost_per_call_usd": None},
            {"target_id": "ollama-qwen", "kind": "local_runtime", "label": "Qwen local", "external_send": False,
             "cli": None, "endpoint_id": "ollama-local", "model_id": "qwen2.5:7b", "cost_per_call_usd": 0.0}],
    }
    cfg.update(over)
    return cfg


class BaseHarness(unittest.TestCase):
    def sobe(self, *extra, token="", **cfg_over):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.claude, self.codex = FakeCli(d, "claude"), FakeCli(d, "codex")
        self.ollama = FakeOllama()
        self.addCleanup(self.ollama.close)
        conf = d / "harness.json"
        conf.write_text(json.dumps(config_harness(self.ollama.url, **cfg_over)))
        self.db = str(d / "alfred.db")
        args = ["--claude", str(self.claude.path), "--codex", str(self.codex.path), "--db", self.db,
                "--harness-config", str(conf), "--harness-estado", str(d / "estado"),
                "--config-dir", str(d / "config"), *extra]
        if token:
            args += ["--token", token]
        cfg = alfred.flags(args)
        self.ponte = alfred.Ponte(cfg)
        alfred.Handler.ponte, alfred.Handler.cfg = self.ponte, cfg
        h = self.ponte.harness_http()
        for ator in ("local", "operador"):  # hardware fixo: nenhum nvidia-smi nos testes
            for frontier in (True, False):
                h.deps(ator, frontier).hardware = CachedHardwareProvider(FixedHardware(), ttl_s=30)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), alfred.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(self.ponte.fechar)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def pedir(self, metodo, rota, doc=None, cabecalhos=None):
        dados = json.dumps(doc).encode() if doc is not None else None
        req = urllib.request.Request(self.base + rota, data=dados, method=metodo,
                                     headers={"Content-Type": "application/json", **(cabecalhos or {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read()), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), dict(e.headers)

    def run_(self, rid="r1", tarefa="Gere um JSON com ok=true", cab=None, **extra):
        return self.pedir("POST", "/v1/harness/run", {"request_id": rid, "subtask": tarefa, **extra}, cab)


class RotaHarness(BaseHarness):
    def test_sucesso_e_historico(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": '{"ok": true}', "cost": 0.0042})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["object"], doc["status"], doc["valid"]), (200, "alfred.harness.resultado",
                                                                         "success", True))
        self.assertEqual(doc["tool_result"], '{"ok": true}')
        self.assertEqual(doc["result"]["cost_usd"], 0.0042)
        _, saude, _ = self.pedir("GET", "/healthz")
        self.assertEqual((saude["custo_usd"], saude["chamadas_sem_custo"]), (0.0042, 0))
        linha = sqlite3.connect(self.db).execute(
            "SELECT rota, ok, custo_usd, provedor FROM chamadas WHERE id='harness-r1'").fetchone()
        self.assertEqual(linha, ("/v1/harness/run", 1, 0.0042, "harness:frontier_cli"))

    def test_request_id_repetido_nao_duplica_chamada(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        a = self.run_(rid="dup")
        b = self.run_(rid="dup")
        self.assertEqual(a[1]["result"], b[1]["result"])
        self.assertEqual(len(self.claude.calls()), 1)
        # concorrente: mesma chave, uma só chamada
        self.claude.queue({"kind": "sleep", "seconds": 1}, {"kind": "ok", "text": "{}"})
        saida = []
        ts = [threading.Thread(target=lambda: saida.append(self.run_(rid="conc")[0])) for _ in range(3)]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.assertEqual(len(self.claude.calls()), 2)
        self.assertEqual(len(saida), 3)

    def test_mesmo_request_id_outro_conteudo_409(self):
        self.sobe()
        self.claude.queue({"kind": "ok", "text": "{}"}, {"kind": "ok", "text": "{}"})
        self.assertEqual(self.run_(rid="x", tarefa="A")[0], 200)
        st, doc, _ = self.run_(rid="x", tarefa="B")
        self.assertEqual((st, doc["error"]["type"], doc["error"]["code"]),
                         (409, "idempotency_conflict", "idempotency_conflict"))
        self.assertEqual(len(self.claude.calls()), 1)

    def test_timeout_classificado(self):
        self.sobe(timeout_s=1)
        self.claude.queue({"kind": "sleep", "seconds": 30})
        self.ollama.enqueue({"kind": "sleep", "seconds": 5})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["error"]["type"], doc["error"]["code"]), (504, "timeout_error", "timeout"))
        self.assertEqual(doc["alfred_harness"]["status"], "failed")
        diario = self.ponte.harness_http().diario.estado(self.ponte.harness_http().app)
        self.assertGreater(diario["chamadas"], 0)
        self.assertEqual(diario["chamadas_debitadas"], 0)

    def test_rate_limit_classificado(self):
        self.sobe()
        self.claude.queue({"kind": "rate"})
        self.ollama.enqueue({"kind": "rate"})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["error"]["type"], doc["error"]["code"]), (429, "rate_limit_error", "rate_limit"))

    def test_login_invalido_sem_fallback(self):
        self.sobe()
        self.claude.queue({"kind": "auth"})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["error"]["type"], doc["error"]["code"]),
                         (502, "provider_authentication_error", "auth_failed"))
        self.assertEqual(self.ollama.chat_calls(), [])  # login inválido não dispara fallback

    def test_recusa_vira_decisao_pendente_e_retoma(self):
        self.sobe()
        self.claude.queue({"kind": "hard_refusal"})
        st, doc, _ = self.run_(tarefa="Compare os sistemas políticos do país X e do país Y")
        self.assertEqual((st, doc["object"], doc["status"]), (202, "alfred.harness.decisao", "awaiting_user_choice"))
        self.assertIsNone(doc["tool_result"])
        rota = doc["decidir_em"]
        alvos = {t["target_id"]: t for t in doc["choice_prompt"]["options"][2]["targets"]}
        self.assertEqual((alvos["codex"]["external_send"], alvos["codex"]["cost_known"]), (True, False))
        self.assertIsNone(alvos["codex"]["cost_usd"])  # desconhecido, nunca zero
        st, est, _ = self.pedir("GET", rota)
        self.assertEqual((st, est["estado"]), (200, "pending"))
        self.assertEqual(self.ollama.chat_calls(), [])  # nada de geração alternativa antes da escolha
        self.codex.queue({"kind": "ok", "text": '{"resposta": 1}'})
        st, filho, _ = self.pedir("POST", rota, {"action": "consult_other", "selected_target": "codex"})
        self.assertEqual((st, filho["status"], filho["tool_result"]), (200, "success", '{"resposta": 1}'))
        st, de_novo, _ = self.pedir("POST", rota, {"action": "consult_other", "selected_target": "codex"})
        self.assertEqual(de_novo["result"], filho["result"])
        self.assertEqual(len(self.codex.calls()), 1)
        st, outra, _ = self.pedir("POST", rota, {"action": "stop"})
        self.assertEqual((st, outra["error"]["code"]), (409, "choice_consumed"))
        _, saude, _ = self.pedir("GET", "/healthz")
        self.assertIsNone(saude["custo_usd"])  # o Codex não informa custo: desconhecido, nunca zero
        self.assertGreaterEqual(saude["chamadas_sem_custo"], 1)

    def test_orcamento_estourado(self):
        self.sobe(max_calls=1)
        self.claude.queue({"kind": "ok", "text": "{}"})
        self.assertEqual(self.run_(rid="a", conversation_id="conv")[0], 200)
        st, doc, _ = self.run_(rid="b", conversation_id="conv")
        self.assertEqual((st, doc["error"]["type"], doc["error"]["code"]),
                         (429, "insufficient_quota", "budget_exhausted"))
        self.assertEqual(len(self.claude.calls()), 1)

    def test_ticket_para_trabalho_longo(self):
        self.sobe("--timeout", "1")
        self.claude.queue({"kind": "sleep", "seconds": 2}, )
        st, doc, _ = self.run_(agendar=True)
        self.assertEqual((st, doc["object"]), (202, "alfred.job"))
        for _ in range(100):
            st, fim, _ = self.pedir("GET", doc["consultar_em"])
            if st != 202:
                break
            time.sleep(0.2)
        self.assertEqual(st, 200)
        self.assertEqual(fim["status"], "success")

    def test_pedido_invalido_e_config_do_cliente_recusada(self):
        self.sobe()
        st, doc, _ = self.pedir("POST", "/v1/harness/run", {"subtask": "x"})
        self.assertEqual((st, doc["error"]["type"]), (400, "invalid_request_error"))
        st, doc, _ = self.run_(config={"permissions": {"tools": True}})
        self.assertEqual(st, 400)
        self.assertEqual(self.claude.calls(), [])
        self.assertEqual(self.pedir("GET", "/v1/harness/escolhas/ch-zzz")[0], 404)

    def test_escolha_invalida_nao_bloqueia_a_valida(self):
        self.sobe()
        self.claude.queue({"kind": "hard_refusal"})
        rota = self.run_()[1]["decidir_em"]
        st, doc, _ = self.pedir("POST", rota, {"action": "consult_other", "selected_target": "nao-existe"})
        self.assertEqual((st, doc["error"]["code"]), (400, "choice_target_unknown"))
        self.codex.queue({"kind": "ok", "text": "{}"})
        st, doc, _ = self.pedir("POST", rota, {"action": "consult_other", "selected_target": "codex"})
        self.assertEqual((st, doc["status"]), (200, "success"))


class Leituras(BaseHarness):
    """Endpoints de leitura do MVP da tela."""

    def test_provedores_sem_chamar_modelo(self):
        self.sobe()
        self.ollama.models = ["qwen2.5:7b", "deepseek-v4.1-flash:cloud"]
        st, doc, _ = self.pedir("GET", "/v1/harness/provedores")
        self.assertEqual((st, doc["modo"], doc["frontier_habilitado"]), (200, "normal", True))
        modelos = {m["model_id"]: m for m in doc["runtimes"][0]["modelos"]}
        self.assertTrue(modelos["deepseek-v4.1-flash:cloud"]["remoto"])
        self.assertFalse(modelos["deepseek-v4.1-flash:cloud"]["usado_no_fallback"])
        destinos = {d["target_id"]: d for d in doc["destinos"]}
        self.assertEqual((destinos["codex"]["external_send"], destinos["codex"]["cost_usd"],
                          destinos["codex"]["cost_known"]), (True, None, False))
        self.assertEqual(self.claude.calls(), [])
        self.assertEqual(self.ollama.chat_calls(), [])

    def test_reservas_orcamento_telemetria(self):
        self.sobe(max_calls=3)
        self.claude.queue({"kind": "ok", "text": "{}", "cost": 0.01})
        self.run_(rid="t1", conversation_id="conv-t")
        st, res, _ = self.pedir("GET", "/v1/harness/reservas")
        self.assertEqual((st, res["reservas"]), (200, []))
        self.assertEqual(res["dispositivos"][0]["id"], "gpu:0")
        st, orc, _ = self.pedir("GET", "/v1/harness/orcamento?conversa=conv-t")
        self.assertEqual((orc["chamadas"]["usadas"], orc["chamadas"]["restantes"], orc["custo_usd"]), (1, 2, 0.01))
        st, lista, _ = self.pedir("GET", "/v1/harness/orcamento")  # G20: sem conversa = todas as conversas
        self.assertEqual(st, 200)
        self.assertIn("conv-t", [c["conversa"] for c in lista["data"]])
        st, tel, _ = self.pedir("GET", "/v1/harness/telemetria")
        linha = next(l for l in tel["historico"] if l["rota"] == "/v1/harness/run")
        self.assertEqual((linha["chamadas"], linha["custo_usd"]), (1, 0.01))
        self.assertIn("generation_calls", tel["harness"]["contadores"])

    def test_decisoes_pendentes_e_custo_desconhecido(self):
        self.sobe()
        self.claude.queue({"kind": "hard_refusal"})
        rota = self.run_(rid="d1", conversation_id="conv-d")[1]["decidir_em"]
        st, dec, _ = self.pedir("GET", "/v1/harness/decisoes")
        self.assertEqual(st, 200)
        self.assertEqual([d["decidir_em"] for d in dec["data"]], [rota])
        self.assertIsNone(next(t for t in dec["data"][0]["destinos"] if t["target_id"] == "codex")["cost_usd"])
        self.pedir("POST", rota, {"action": "stop"})
        self.assertEqual(self.pedir("GET", "/v1/harness/decisoes")[1]["data"], [])
        st, orc, _ = self.pedir("GET", "/v1/harness/orcamento?conversa=conv-d")
        self.assertIsNone(orc["custo_usd"])  # a recusa estruturada não informou custo: desconhecido
        self.assertEqual(orc["chamadas_sem_custo"], 1)


class Acesso(BaseHarness):
    def test_token_exigido(self):
        self.sobe(token="segredo-de-teste-123")
        self.claude.queue({"kind": "ok", "text": "{}"})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["error"]["type"]), (401, "authentication_error"))
        st, doc, _ = self.run_(cab={"Authorization": "Bearer errado"})
        self.assertEqual(st, 401)
        st, doc, _ = self.run_(cab={"Authorization": "Bearer segredo-de-teste-123"})
        self.assertEqual(st, 200)
        self.assertNotIn("segredo-de-teste-123", json.dumps(doc))

    def test_sem_token_so_localhost(self):
        self.sobe()
        h = alfred.Handler.__new__(alfred.Handler)
        h.cfg = alfred.Handler.cfg
        h.client_address = ("10.0.0.7", 5555)
        enviado = []
        h.erro = lambda codigo, msg, tipo="": enviado.append((codigo, tipo))
        self.assertFalse(h.harness_liberado())
        self.assertEqual(enviado, [(403, "permission_error")])


class ModoPrivado(BaseHarness):
    def test_privado_nao_chama_cli_nem_oferece_destino_externo(self):
        self.sobe("--modo", "privado")
        self.ollama.enqueue({"text": '{"local": true}'})
        st, doc, _ = self.run_()
        self.assertEqual((st, doc["status"], doc["result"]["source"]), (200, "success", "local_subagent"))
        self.assertEqual(self.claude.calls(), [])
        self.assertEqual(doc["result"]["frontier_attempts"], 0)
        h = self.ponte.harness_http()
        self.assertEqual([t.target_id for t in h.config.choice_targets], ["ollama-qwen"])
        st, saude, _ = self.pedir("GET", "/healthz")
        self.assertEqual(saude["modo"], "privado")


if __name__ == "__main__":
    unittest.main(verbosity=2)
