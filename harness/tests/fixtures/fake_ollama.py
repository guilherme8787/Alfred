"""Servidor Ollama fake em loopback com respostas enfileiradas."""
import http.server
import json
import threading
import time
from typing import List


class FakeOllama:
    def __init__(self, models=("qwen2.5:7b",)) -> None:
        self.models = list(models)
        self.digests = {}   # nome → identidade do modelo
        self.sizes = {}     # nome → bytes (2.3.1: só aparece no /api/tags quando o teste define)
        self.fora = False   # True: responde 503 em tudo (Ollama "parado")
        self.queue: List[dict] = []
        self.memory_queue: List[dict] = []
        self.memory_requests: List[dict] = []
        self.requests: List[dict] = []
        self.lock = threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj, ctype="application/json"):
                data = (json.dumps(obj) + ("\n" if ctype != "application/json" else "")).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                if outer.fora:
                    return self._send(503, {"error": "parado"})
                self._send(200, {"models": [{"name": m, "details": {"quantization_level": "Q4_K_M"},
                                             **({"size": outer.sizes[m]} if m in outer.sizes else {}),
                                             **({"digest": outer.digests[m]} if m in outer.digests else {})}
                                            for m in outer.models]})

            def do_POST(self):
                if outer.fora:
                    return self._send(503, {"error": "parado"})
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer.lock:
                    if self.path == "/api/generate" and body.get("system", "").startswith("ALFRED_MEMORIA_AUTO:"):
                        outer.memory_requests.append(body)
                        item = outer.memory_queue.pop(0) if outer.memory_queue else {"itens": []}
                        return self._send(200, {"response": json.dumps(item), "done": True})
                    outer.requests.append({"path": self.path, "body": body})
                    item = outer.queue.pop(0) if outer.queue else {"kind": "ok", "text": "{}"}
                kind = item.get("kind", "ok")
                if self.path == "/api/generate":
                    if kind == "sleep":
                        time.sleep(item.get("seconds", 5))
                    return self._send(200, {"response": item.get("text", ""), "done": True})
                if kind == "sleep":
                    time.sleep(item.get("seconds", 5))
                    kind = "ok"
                if kind == "oom":
                    return self._send(500, {"error": "CUDA error: out of memory"})
                if kind == "rate":
                    return self._send(429, {"error": "busy"})
                self._send(200, {"message": {"role": "assistant", "content": item.get("text", "{}")}, "done": True},
                           "application/x-ndjson")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def enqueue(self, *items: dict) -> None:
        with self.lock:
            self.queue.extend(items)

    def chat_calls(self) -> list:
        return [r for r in self.requests if r["path"] == "/api/chat"]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
