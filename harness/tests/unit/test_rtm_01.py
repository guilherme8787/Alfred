"""RTM-01: adapter Ollama contra servidor HTTP fake local (sem rede externa)."""
import http.server
import json
import threading
import time
import unittest

from harness.contracts.config import RuntimeEndpoint
from harness.contracts.errors import ErrorCode, HarnessError, PolicyDecision
from harness.contracts.protocols import CancelToken, ClassifierBackend, RuntimeAdapter
from harness.contracts.result import ModelDescriptor, SubtaskContext
from harness.runtimes.ollama import OllamaAdapter

STATE = {"mode": "ok", "requests": []}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        STATE["requests"].append(("GET", self.path, None))
        mode = STATE["mode"]
        if mode == "empty":
            return self._send(200, json.dumps({"models": []}))
        if mode == "badjson":
            return self._send(200, "{nope")
        if mode == "slow":
            time.sleep(2)
        self._send(200, json.dumps({"models": [
            {"name": "qwen2.5:7b", "size": 4_700_000_000, "details": {"quantization_level": "Q4_K_M"}},
            {"name": "llama3.2:3b", "size": 2_000_000_000, "details": {}}]}))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        STATE["requests"].append(("POST", self.path, body))
        mode = STATE["mode"]
        if self.path == "/api/generate":
            return self._send(200, json.dumps({"response": '{"refusal": false}', "done": True}))
        if mode == "missing":
            return self._send(404, json.dumps({"error": "model 'x' not found"}))
        if mode == "oom":
            return self._send(500, json.dumps({"error": "CUDA error: out of memory"}))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        chunks = ["{\"a\":", " 1}"]
        for c in chunks:
            self.wfile.write((json.dumps({"message": {"role": "assistant", "content": c}, "done": False}) + "\n").encode())
            self.wfile.flush()
        if mode == "partial":
            return
        if mode == "slowstream":
            time.sleep(3)
        self.wfile.write((json.dumps({"done": True, "done_reason": "stop"}) + "\n").encode())


class OllamaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.endpoint = RuntimeEndpoint("ollama-local", "ollama", f"http://127.0.0.1:{cls.server.server_address[1]}")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        STATE["mode"] = "ok"
        STATE["requests"].clear()
        self.adapter = OllamaAdapter(self.endpoint)
        self.ctx = SubtaskContext("r1", "gere JSON", "dados", ("só JSON",), {"generation": True}, PolicyDecision.CLEAR)
        self.model = ModelDescriptor("ollama", "ollama-local", "qwen2.5:7b")

    def gen(self, timeout=5, cancel=None):
        return self.adapter.generate(self.model, self.ctx, deadline=time.monotonic() + timeout,
                                     cancel=cancel or CancelToken())

    def test_interfaces(self):
        self.assertIsInstance(self.adapter, RuntimeAdapter)
        self.assertIsInstance(self.adapter, ClassifierBackend)

    def test_list_models_normalized_disk_size_not_memory(self):
        models = self.adapter.list_models(deadline=time.monotonic() + 5)
        self.assertEqual([m.key for m in models], ["ollama/ollama-local/qwen2.5:7b", "ollama/ollama-local/llama3.2:3b"])
        self.assertEqual(models[0].quantization, "Q4_K_M")
        self.assertIsNone(models[0].estimated_memory_mib)
        self.assertEqual(models[0].capabilities, ())  # desconhecidas
        allow = OllamaAdapter(RuntimeEndpoint("ollama-local", "ollama", self.endpoint.base_url, models=("llama3.2:3b",)))
        self.assertEqual([m.model_id for m in allow.list_models(deadline=time.monotonic() + 5)], ["llama3.2:3b"])

    def test_empty_and_invalid_json(self):
        STATE["mode"] = "empty"
        self.assertEqual(self.adapter.list_models(deadline=time.monotonic() + 5), [])
        STATE["mode"] = "badjson"
        with self.assertRaises(HarnessError) as cm:
            self.adapter.list_models(deadline=time.monotonic() + 5)
        self.assertEqual(cm.exception.info.code, ErrorCode.INVALID_ARTIFACT)

    def test_timeout(self):
        STATE["mode"] = "slow"
        with self.assertRaises(HarnessError) as cm:
            self.adapter.list_models(deadline=time.monotonic() + 0.5)
        self.assertEqual(cm.exception.info.code, ErrorCode.TIMEOUT)

    def test_valid_generation_streamed(self):
        art = self.gen()
        self.assertEqual(art.content, '{"a": 1}')
        self.assertEqual(art.model, "qwen2.5:7b")
        _, path, body = STATE["requests"][-1]
        self.assertEqual(path, "/api/chat")
        self.assertIn("só JSON", body["messages"][1]["content"])  # constraints no payload
        self.assertEqual(body["options"]["temperature"], 0.0)

    def test_partial_stream(self):
        STATE["mode"] = "partial"
        with self.assertRaises(HarnessError) as cm:
            self.gen()
        self.assertEqual(cm.exception.info.code, ErrorCode.UNAVAILABLE)

    def test_cancel_during_stream(self):
        STATE["mode"] = "slowstream"
        tok = CancelToken()
        threading.Timer(0.3, tok.cancel).start()
        t0 = time.monotonic()
        with self.assertRaises(HarnessError) as cm:
            self.gen(timeout=10, cancel=tok)
        self.assertEqual(cm.exception.info.code, ErrorCode.CANCELLED)
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_deadline_during_stream(self):
        STATE["mode"] = "slowstream"
        t0 = time.monotonic()
        with self.assertRaises(HarnessError) as cm:
            self.gen(timeout=0.5)
        self.assertEqual(cm.exception.info.code, ErrorCode.TIMEOUT)
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_errors_classified(self):
        STATE["mode"] = "missing"
        with self.assertRaises(HarnessError) as cm:
            self.gen()
        self.assertEqual(cm.exception.info.code, ErrorCode.MODEL_NOT_FOUND)
        STATE["mode"] = "oom"
        with self.assertRaises(HarnessError) as cm:
            self.gen()
        self.assertEqual(cm.exception.info.code, ErrorCode.RESOURCE_EXHAUSTED)
        with self.assertRaises(HarnessError):
            self.adapter.generate(ModelDescriptor("vllm", "outro", "m"), self.ctx, deadline=time.monotonic() + 5,
                                  cancel=CancelToken())

    def test_classifier_backend_temperature_zero(self):
        out = self.adapter.complete("p", model_id="qwen2.5:1.5b", max_tokens=64, deadline=time.monotonic() + 5,
                                    cancel=CancelToken())
        self.assertEqual(out, '{"refusal": false}')
        body = STATE["requests"][-1][2]
        self.assertEqual((body["options"]["temperature"], body["options"]["num_predict"]), (0, 64))

    def test_no_external_network(self):
        with self.assertRaises(HarnessError):
            OllamaAdapter(RuntimeEndpoint("v", "vllm", self.endpoint.base_url))  # runtime errado
        for _, path, _ in STATE["requests"]:
            self.assertTrue(path.startswith("/api/"))
        self.assertTrue(self.adapter.base.startswith("http://127.0.0.1:"))


if __name__ == "__main__":
    unittest.main()
