#!/usr/bin/env python3
# teste_hardening.py — T5: token obrigatório, Host/Origin forjados, Content-Type e /healthz mínimo.
import http.client
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import teste_alfred  # noqa: E402,F401  (ambiente isolado dos testes da ponte)
import alfred  # noqa: E402
from teste_harness_http import BaseHarness  # noqa: E402

TOKEN = "tok-hardening-0123456789abcdef"


class Navegador(BaseHarness):
    def bruto(self, metodo, rota, corpo=None, cab=None):
        """Pedido HTTP cru, para forjar Host/Origin/Content-Type."""
        porta = int(self.base.rsplit(":", 1)[1])
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=30)
        c.putrequest(metodo, rota, skip_host=True, skip_accept_encoding=True)
        cab = {"Host": f"127.0.0.1:{porta}", **(cab or {})}
        for k, v in cab.items():
            if v is not None:
                c.putheader(k, v)
        dados = corpo.encode() if isinstance(corpo, str) else corpo
        c.putheader("Content-Length", str(len(dados or b"")))
        c.endheaders(dados)
        r = c.getresponse()
        doc = json.loads(r.read() or b"{}")
        c.close()
        return r.status, doc

    def test_t5_401_sem_token(self):
        self.sobe(token=TOKEN)
        st, doc = self.bruto("POST", "/v1/harness/run", '{"request_id":"a","subtask":"b"}',
                             {"Content-Type": "application/json"})
        self.assertEqual((st, doc["error"]["type"]), (401, "authentication_error"))

    def test_t5_403_host_forjado(self):
        self.sobe(token=TOKEN)
        auth = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}
        for host in ("evil.example:8765", "attacker.local", "127.0.0.1.nip.io", ""):
            st, doc = self.bruto("GET", "/v1/harness/decisoes", cab={**auth, "Host": host or None})
            self.assertEqual((st, doc["error"]["type"]), (403, "permission_error"), host)
        st, _ = self.bruto("GET", "/v1/harness/decisoes", cab={**auth, "Host": "localhost:1"})
        self.assertEqual(st, 200)

    def test_t5_403_origin_de_navegador(self):
        self.sobe(token=TOKEN)
        auth = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}
        for origem in ("https://evil.example", "http://127.0.0.1:8765", "null"):
            st, doc = self.bruto("POST", "/v1/harness/run", '{"request_id":"o","subtask":"x"}',
                                 {**auth, "Origin": origem})
            self.assertEqual(st, 403, origem)
        self.assertEqual(self.claude.calls(), [])

    def test_t5_415_sem_json(self):
        self.sobe(token=TOKEN)
        auth = {"Authorization": "Bearer " + TOKEN}
        for tipo in (None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
            st, doc = self.bruto("POST", "/v1/chat/completions",
                                 '{"messages":[{"role":"user","content":"oi"}]}', {**auth, "Content-Type": tipo})
            self.assertEqual((st, doc["error"]["type"]), (415, "invalid_request_error"), tipo)
        st, _ = self.bruto("POST", "/v1/harness/run", '{"request_id":"j","subtask":"x"}',
                           {**auth, "Content-Type": "application/json; charset=utf-8"})
        self.assertNotEqual(st, 415)

    def test_t5_healthz_minimo_sem_token(self):
        self.sobe(token=TOKEN)
        st, doc = self.bruto("GET", "/healthz")
        self.assertEqual((st, set(doc)), (200, {"ok", "servico", "versao"}))
        st, doc = self.bruto("GET", "/healthz", cab={"Authorization": "Bearer " + TOKEN})
        self.assertIn("modo", doc)


class Processo(unittest.TestCase):
    def test_t5_main_gera_token_0600_e_exige_loopback(self):
        d = tempfile.mkdtemp(prefix="teste-hardening-")
        arq = os.path.join(d, "cfg", "token")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
        s.close()
        self.assertEqual(alfred.main(["--addr", "0.0.0.0:1", "--claude", "/bin/false"]), 2)  # sem --permitir-rede
        parar = threading.Event()
        t = threading.Thread(target=alfred.main, args=(["--addr", f"127.0.0.1:{porta}", "--claude", "/bin/false",
                                                        "--token-arquivo", arq, "--sem-historico"], parar),
                             daemon=True)
        t.start()
        try:
            for _ in range(50):
                if os.path.exists(arq):
                    break
                time.sleep(0.1)
            with open(arq) as f:
                token = f.read().strip()
            self.assertGreaterEqual(len(token), 32)
            self.assertEqual(stat.S_IMODE(os.stat(arq).st_mode), 0o600)
            for _ in range(50):
                try:
                    c = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
                    try:
                        c.request("GET", "/v1/models")
                        st = c.getresponse().status
                    finally:
                        c.close()
                    break
                except OSError:
                    time.sleep(0.1)
            self.assertEqual(st, 401)  # sem token configurado no ambiente, o processo exige o gerado
        finally:
            parar.set()
            t.join(10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
