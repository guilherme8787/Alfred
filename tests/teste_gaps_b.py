#!/usr/bin/env python3
# Fase S, B2 — gaps do B0–B6 que tinham cobertura só indireta (telas/T10) e ganham teste funcional direto:
# G11 diagnóstico só de leitura, G14 eventos SSE, G18 pergunta na decisão (só para o dono),
# G21 decisor técnico informado, G24 bridge e alfred no mesmo estado de decisões.
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from teste_harness_http import BaseHarness  # noqa: E402

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


class G11Diagnostico(BaseHarness):
    def test_diagnostico_so_leitura_com_proximo_passo(self):
        self.sobe()
        antes = (len(self.claude.calls()), len(self.codex.calls()), len(self.ollama.chat_calls()))
        st, d, _ = self.pedir("POST", "/v1/harness/diagnostico", {})
        self.assertEqual(st, 200, d)
        itens = d.get("itens") or d.get("data") or []
        self.assertTrue(itens, d)
        for it in itens:
            self.assertIn("ok", it)
            if not it["ok"]:
                self.assertTrue(it.get("proximo_passo"), it)   # todo problema vem com o próximo passo
        self.assertEqual((len(self.claude.calls()), len(self.codex.calls()), len(self.ollama.chat_calls())), antes)


class G14Eventos(BaseHarness):
    def test_sse_entrega_evento_so_com_ids(self):
        self.sobe()
        host, porta = self.base.rsplit("//", 1)[1].split(":")
        con = http.client.HTTPConnection(host, int(porta), timeout=10)
        con.request("GET", "/v1/eventos", headers={"Accept": "text/event-stream"})
        resp = con.getresponse()
        self.assertEqual((resp.status, resp.getheader("Content-Type", "").split(";")[0]), (200, "text/event-stream"))
        linhas = []

        def ler():
            try:
                while True:
                    linha = resp.fp.readline().decode()
                    if not linha:
                        return
                    linhas.append(linha)
                    if linha.startswith("data:") and "decisao_nova" in "".join(linhas[-3:]):
                        return
            except OSError:
                return
        th = threading.Thread(target=ler, daemon=True)
        th.start()
        time.sleep(0.3)
        self.claude.queue({"kind": "hard_refusal"})
        st, doc, _ = self.pedir("POST", "/v1/harness/run", {"request_id": "g14", "subtask": "pergunta secreta g14"})
        self.assertEqual(st, 202, doc)
        th.join(10)
        con.close()
        texto = "".join(linhas)
        self.assertIn("decisao_nova", texto)
        self.assertIn(doc["choice_id"] if "choice_id" in doc else doc["decidir_em"].rsplit("/", 1)[1], texto)
        self.assertNotIn("pergunta secreta", texto)   # evento só leva ids


class G18PerguntaNaDecisao(BaseHarness):
    def test_pergunta_volta_so_para_o_dono(self):
        self.sobe(token="tok-g18")
        cab = {"Authorization": "Bearer tok-g18"}
        self.claude.queue({"kind": "hard_refusal"})
        st, doc, _ = self.pedir("POST", "/v1/harness/run", {"request_id": "g18", "subtask": "texto original g18"}, cab)
        self.assertEqual(st, 202, doc)
        st, esc, _ = self.pedir("GET", doc["decidir_em"], None, cab)
        self.assertEqual((st, esc["pergunta"]), (200, "texto original g18"))
        st, sem, _ = self.pedir("GET", doc["decidir_em"])
        self.assertEqual(st, 401)                     # sem token: nem a decisão, nem a pergunta


class G21Decisor(BaseHarness):
    def test_decisor_tecnico_informado(self):
        self.sobe()
        st, cfg, _ = self.pedir("GET", "/v1/config")
        self.assertEqual(st, 200, cfg)
        self.assertIs(cfg["decisor_configurado"], False)
        st, val, _ = self.pedir("GET", "/v1/harness/validadores")
        self.assertIs(val["decisor_configurado"], False)


class G24MesmoEstado(unittest.TestCase):
    def test_bridge_e_alfred_usam_o_mesmo_estado(self):
        env = {**os.environ, "ALFRED_HARNESS_ESTADO": "/tmp/estado-compartilhado-g24"}
        env.pop("HARNESS_STATE_DIR", None)
        codigo = ("import sys; sys.path[:0]=['backend', 'harness/src']; import alfred; "
                  "from harness.integration import bridge; import argparse; "
                  "print(alfred.flags([]).harness_estado); "
                  "p = argparse.ArgumentParser(); import inspect; "
                  "src = inspect.getsource(bridge); print('ALFRED_HARNESS_ESTADO' in src)")
        r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        alfred_estado, bridge_le = r.stdout.split()
        self.assertEqual(alfred_estado, "/tmp/estado-compartilhado-g24")
        self.assertEqual(bridge_le, "True")


if __name__ == "__main__":
    unittest.main()
