"""RTM-03: adapter vLLM contra HTTP fake local."""
import http.server
import json
import threading
import time
import unittest

from harness.contracts.config import RuntimeEndpoint
from harness.contracts.errors import ErrorCode, HarnessError, PolicyDecision
from harness.contracts.protocols import CancelToken, RuntimeAdapter
from harness.contracts.result import ModelDescriptor, SubtaskContext
from harness.runtimes.vllm import VLLMAdapter

S = {"mode": "ok", "bodies": []}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj, headers=None):
        data = (obj if isinstance(obj, bytes) else json.dumps(obj).encode())
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def do_GET(self):
        self.send(200, {"data": [{"id": "Qwen/Qwen2.5-7B-Instruct", "max_model_len": 32768},
                                 {"id": "Qwen/Qwen2.5-7B-Instruct-AWQ", "max_model_len": 8192}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        S["bodies"].append(body)
        m = S["mode"]
        if m == "429":
            return self.send(429, {"error": "overloaded"}, {"Retry-After": "3"})
        if m == "missing":
            return self.send(404, {"object": "error", "message": f"The model `{body['model']}` does not exist."})
        if m == "malformed":
            return self.send(200, b"{\"choices\": [")
        if m == "slow":
            time.sleep(3)
        self.send(200, {"model": body["model"], "choices": [{"message": {"content": "{\"x\": 1}"},
                                                             "finish_reason": "stop"}]})


class VLLMTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.ep = RuntimeEndpoint("vllm-1", "vllm", f"http://127.0.0.1:{cls.server.server_address[1]}")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        S["mode"] = "ok"
        S["bodies"].clear()
        self.adapter = VLLMAdapter(self.ep, capabilities={"Qwen/Qwen2.5-7B-Instruct": ("json", "code")},
                                   estimated_memory_mib={"Qwen/Qwen2.5-7B-Instruct": 15000})
        self.ctx = SubtaskContext("r", "t", "d", ("c",), {"generation": True}, PolicyDecision.CLEAR)
        self.model = ModelDescriptor("vllm", "vllm-1", "Qwen/Qwen2.5-7B-Instruct")

    def gen(self, model=None, cancel=None, timeout=5):
        return self.adapter.generate(model or self.model, self.ctx, deadline=time.monotonic() + timeout,
                                     cancel=cancel or CancelToken())

    def err(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info

    def test_exact_ids_and_configured_capabilities(self):
        self.assertIsInstance(self.adapter, RuntimeAdapter)
        models = self.adapter.list_models(deadline=time.monotonic() + 5)
        self.assertEqual([m.model_id for m in models], ["Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-7B-Instruct-AWQ"])
        self.assertEqual(models[0].capabilities, ("json", "code"))
        self.assertEqual(models[1].capabilities, ())  # não declarado => desconhecido
        self.assertEqual((models[0].context_tokens, models[0].estimated_memory_mib), (32768, 15000))
        self.assertEqual(self.gen().content, '{"x": 1}')
        self.assertEqual(S["bodies"][-1]["model"], "Qwen/Qwen2.5-7B-Instruct")

    def test_overload_recoverable_with_retry_after(self):
        S["mode"] = "429"
        info = self.err(self.gen)
        self.assertEqual((info.code, info.recoverable, info.retry_after_s), (ErrorCode.RATE_LIMIT, True, 3.0))

    def test_missing_model_is_setup(self):
        S["mode"] = "missing"
        info = self.err(lambda: self.gen(ModelDescriptor("vllm", "vllm-1", "qwen2.5-7b")))
        self.assertEqual(info.code, ErrorCode.MODEL_NOT_FOUND)
        self.assertFalse(info.recoverable)

    def test_malformed_and_cancel(self):
        S["mode"] = "malformed"
        self.assertEqual(self.err(self.gen).code, ErrorCode.INVALID_ARTIFACT)
        S["mode"] = "slow"
        tok = CancelToken()
        threading.Timer(0.2, tok.cancel).start()
        t0 = time.monotonic()
        self.assertEqual(self.err(lambda: self.gen(cancel=tok)).code, ErrorCode.CANCELLED)
        self.assertLess(time.monotonic() - t0, 2)

    def test_endpoints_fixed_by_operator(self):
        with self.assertRaises(HarnessError):
            VLLMAdapter(RuntimeEndpoint("x", "ollama", self.ep.base_url))
        pinned = VLLMAdapter(RuntimeEndpoint("vllm-1", "vllm", self.ep.base_url, models=("Qwen/Qwen2.5-7B-Instruct",)))
        self.assertEqual(len(pinned.list_models(deadline=time.monotonic() + 5)), 1)
        info = self.err(lambda: pinned.generate(ModelDescriptor("vllm", "vllm-1", "Qwen/Qwen2.5-7B-Instruct-AWQ"),
                                                self.ctx, deadline=time.monotonic() + 5, cancel=CancelToken()))
        self.assertEqual(info.code, ErrorCode.MODEL_NOT_FOUND)
        self.assertEqual(self.err(lambda: self.gen(ModelDescriptor("vllm", "outro-endpoint", "m"))).code,
                         ErrorCode.INVALID_CONFIG)


if __name__ == "__main__":
    unittest.main()
