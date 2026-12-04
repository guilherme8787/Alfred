"""RTM-02: adapter LM Studio contra HTTP fake local."""
import http.server
import json
import threading
import time
import unittest

from harness.contracts.config import RuntimeEndpoint
from harness.contracts.errors import ErrorCode, HarnessError, PolicyDecision
from harness.contracts.protocols import CancelToken, RuntimeAdapter
from harness.contracts.result import ModelDescriptor, SubtaskContext
from harness.runtimes.lmstudio import LMStudioAdapter

SECRET = "sk-lmstudio-canary-998877"
S = {"mode": "ok", "auth": []}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        S["auth"].append(self.headers.get("Authorization"))
        m = S["mode"]
        if m == "401":
            return self.send(401, {"error": "unauthorized"})
        if self.path == "/api/v0/models":
            if m in ("v1only", "empty"):
                return self.send(404, {"error": "not found"})
            return self.send(200, {"data": [
                {"id": "qwen2.5-7b-instruct", "type": "llm", "max_context_length": 32768, "quantization": "Q4_K_M",
                 "capabilities": ["tool_use"]},
                {"id": "nomic-embed", "type": "embeddings"},
                {"id": "llava", "type": "vlm"}]})
        if self.path == "/v1/models":
            if m == "empty":
                return self.send(200, {"data": []})
            return self.send(200, {"data": [{"id": "qwen2.5-7b-instruct"}, {"id": "text-embedding-x"}]})
        self.send(404, {})

    def do_POST(self):
        S["auth"].append(self.headers.get("Authorization"))
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        m = S["mode"]
        if m == "404":
            return self.send(404, {"error": f"model {body['model']} not found"})
        if m == "401":
            return self.send(401, {"error": "bad key"})
        if m == "emptycontent":
            return self.send(200, {"choices": [{"message": {"role": "assistant", "content": ""}}]})
        if m == "filter":
            return self.send(200, {"choices": [{"message": {"content": None, "refusal": "I can't"},
                                                 "finish_reason": "content_filter"}]})
        self.send(200, {"choices": [{"message": {"role": "assistant", "content": "print('ok')"},
                                     "finish_reason": "stop"}]})


class Logger:
    def __init__(self):
        self.lines = []

    def log(self, event, *, correlation_id, **fields):
        self.lines.append(json.dumps({"event": event, **fields}))


class LMStudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        S["mode"] = "ok"
        S["auth"].clear()
        self.logger = Logger()
        self.adapter = LMStudioAdapter(RuntimeEndpoint("lms", "lmstudio", self.url, api_key_env="LMS_KEY"),
                                       env={"LMS_KEY": SECRET}, logger=self.logger)
        self.ctx = SubtaskContext("r", "escreva python", "", ("sem rede",), {"generation": True}, PolicyDecision.CLEAR)

    def gen(self):
        return self.adapter.generate(ModelDescriptor("lmstudio", "lms", "qwen2.5-7b-instruct"), self.ctx,
                                     deadline=time.monotonic() + 5, cancel=CancelToken())

    def expect(self, code, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        self.assertEqual(cm.exception.info.code, code)
        self.assertNotIn(SECRET, str(cm.exception))

    def test_list_negotiated_metadata(self):
        self.assertIsInstance(self.adapter, RuntimeAdapter)
        models = self.adapter.list_models(deadline=time.monotonic() + 5)
        self.assertEqual([m.model_id for m in models], ["qwen2.5-7b-instruct", "llava"])
        q = models[0]
        self.assertEqual((q.context_tokens, q.quantization, q.capabilities), (32768, "Q4_K_M", ("tool_use",)))
        self.assertIn("vision", models[1].capabilities)

    def test_v1_fallback_does_not_assume_capabilities(self):
        S["mode"] = "v1only"
        models = self.adapter.list_models(deadline=time.monotonic() + 5)
        self.assertEqual([m.model_id for m in models], ["qwen2.5-7b-instruct"])
        self.assertEqual((models[0].capabilities, models[0].context_tokens), ((), None))
        S["mode"] = "empty"
        self.assertEqual(self.adapter.list_models(deadline=time.monotonic() + 5), [])

    def test_valid_generation(self):
        art = self.gen()
        self.assertEqual(art.content, "print('ok')")
        self.assertIn(f"Bearer {SECRET}", S["auth"])  # chave enviada só no header

    def test_errors(self):
        S["mode"] = "404"
        self.expect(ErrorCode.MODEL_NOT_FOUND, self.gen)
        S["mode"] = "401"
        self.expect(ErrorCode.AUTH_FAILED, self.gen)
        self.expect(ErrorCode.AUTH_FAILED, lambda: self.adapter.list_models(deadline=time.monotonic() + 5))
        S["mode"] = "emptycontent"
        self.expect(ErrorCode.INVALID_ARTIFACT, self.gen)
        S["mode"] = "filter"
        self.expect(ErrorCode.PROVIDER_REFUSAL, self.gen)

    def test_secret_never_logged(self):
        self.gen()
        S["mode"] = "401"
        with self.assertRaises(HarnessError):
            self.gen()
        self.assertTrue(self.logger.lines)
        self.assertFalse([line for line in self.logger.lines if SECRET in line])

    def test_remote_endpoint_rejected(self):
        with self.assertRaises(HarnessError):
            LMStudioAdapter(RuntimeEndpoint("o", "ollama", self.url))


if __name__ == "__main__":
    unittest.main()
