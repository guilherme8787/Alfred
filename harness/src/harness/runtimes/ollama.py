"""Adapter Ollama (RTM-01): discovery /api/tags e geração /api/chat.

Endpoint vem só da allowlist local do operador. ``size`` de /api/tags é
tamanho em disco: não é usado como estimativa de memória (fica null).
Também implementa ClassifierBackend (/api/generate, temperature=0) para o
classificador semântico de recusas; não instala nem baixa modelos.
"""
from __future__ import annotations

import json
import threading
from typing import Any, List, Mapping, Optional

from harness.contracts.config import RuntimeEndpoint, is_loopback_url
from harness.contracts.errors import ErrorCode, HarnessError, ResultSource
from harness.contracts.protocols import CancelToken, Clock, HttpResponse, HttpTransport, SystemClock, \
    UrllibHttpTransport
from harness.contracts.result import Artifact, ModelDescriptor, SubtaskContext

RUNTIME_ID = "ollama"


def is_remote_model(model_id: str) -> bool:
    """Modelos ``*:cloud``/``*-cloud`` do Ollama rodam em servidor externo: enviar a
    eles é envio externo, mesmo com o endpoint em loopback."""
    tag = (model_id or "").lower().rsplit(":", 1)
    return (len(tag) == 2 and (tag[1] == "cloud" or tag[1].endswith("-cloud"))) or tag[0].endswith("-cloud")


EMBEDDING_FAMILIES = ("bert", "nomic-bert", "jina-bert", "xlm-roberta", "bge", "e5")


def is_embedding_model(model_id: str, details: Optional[Mapping[str, Any]] = None) -> bool:
    """Modelo de embedding (não conversa): nome com "embed" ou família de codificador (bert & cia.).
    Nunca entra como modelo de conversa (2.3.1)."""
    if "embed" in (model_id or "").lower():
        return True
    det = details if isinstance(details, Mapping) else {}
    fams = [det.get("family")] + list(det.get("families") or [] if isinstance(det.get("families"), list) else [])
    return any(isinstance(f, str) and f.lower() in EMBEDDING_FAMILIES for f in fams)


MAX_LIST_BYTES = 4 * 1024 * 1024


def _json(body: bytes, what: str) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, f"Ollama: JSON inválido em {what}") from None


def _http_error(resp: HttpResponse, what: str) -> HarnessError:
    text = resp.body[:500].decode("utf-8", errors="replace").lower()
    if resp.status == 404 or "not found" in text:
        return HarnessError.of(ErrorCode.MODEL_NOT_FOUND, f"Ollama: modelo ausente em {what}")
    if "out of memory" in text or "cuda error" in text or "insufficient memory" in text:
        return HarnessError.of(ErrorCode.RESOURCE_EXHAUSTED, "Ollama: memória insuficiente")
    if resp.status == 429:
        return HarnessError.of(ErrorCode.RATE_LIMIT, "Ollama: sobrecarga")
    if resp.status in (401, 403):
        return HarnessError.of(ErrorCode.AUTH_FAILED, "Ollama: acesso negado")
    if resp.status >= 500:
        return HarnessError.of(ErrorCode.UNAVAILABLE, f"Ollama: erro {resp.status}")
    return HarnessError.of(ErrorCode.UNKNOWN, f"Ollama: status {resp.status} em {what}")


def call_cancellable(fn, *, cancel: CancelToken, deadline: float, clock: Clock, slice_s: float = 0.02):
    """Executa I/O bloqueante em thread; cancelamento/deadline liberam o chamador já.

    O transporte stdlib não interrompe um read bloqueado ao fechar a resposta
    de outra thread; a thread trabalhadora é daemon e limitada pelo timeout
    do socket.
    """
    box: dict = {}
    done = threading.Event()

    def worker() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # repassado ao chamador
            box["error"] = exc
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True).start()
    while not done.wait(slice_s):
        if cancel.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "requisição cancelada")
        if clock.monotonic() >= deadline:
            raise HarnessError.of(ErrorCode.TIMEOUT, "deadline excedido aguardando runtime")
    if "error" in box:
        raise box["error"]
    return box["value"]


class OllamaAdapter:
    runtime_id = RUNTIME_ID

    def __init__(self, endpoint: RuntimeEndpoint, transport: Optional[HttpTransport] = None,
                 clock: Optional[Clock] = None, max_response_bytes: int = 1_048_576,
                 temperature: float = 0.0) -> None:
        if endpoint.runtime != RUNTIME_ID or not is_loopback_url(endpoint.base_url):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "endpoint Ollama inválido ou fora da allowlist local")
        self.endpoint = endpoint
        self.base = endpoint.base_url.rstrip("/")
        self.transport = transport or UrllibHttpTransport()
        self.clock = clock or SystemClock()
        self.max_response_bytes = max_response_bytes
        self.temperature = temperature

    def _timeout(self, deadline: float) -> float:
        left = deadline - self.clock.monotonic()
        if left <= 0:
            raise HarnessError.of(ErrorCode.TIMEOUT, "Ollama: deadline excedido")
        return left

    def list_models(self, *, deadline: float) -> List[ModelDescriptor]:
        resp = self.transport.request("GET", self.base + "/api/tags", headers={"Accept": "application/json"},
                                      body=None, timeout_s=self._timeout(deadline), cancel=CancelToken(),
                                      max_bytes=MAX_LIST_BYTES)
        if resp.status != 200:
            raise _http_error(resp, "/api/tags")
        if resp.truncated:
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "Ollama: lista de modelos excedeu limite")
        data = _json(resp.body, "/api/tags")
        models = data.get("models") if isinstance(data, Mapping) else None
        if not isinstance(models, list):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "Ollama: campo models ausente")
        allow = set(self.endpoint.models)
        out: List[ModelDescriptor] = []
        for m in models:
            if not isinstance(m, Mapping):
                continue
            name = m.get("name") or m.get("model")
            if not isinstance(name, str) or not name or (allow and name not in allow):
                continue
            details = m.get("details") if isinstance(m.get("details"), Mapping) else {}
            if is_embedding_model(name, details):
                continue  # embedding não gera texto: nunca é modelo de conversa
            quant = details.get("quantization_level")
            out.append(ModelDescriptor(RUNTIME_ID, self.endpoint.endpoint_id, name, (),
                                       None, quant if isinstance(quant, str) and quant else None, None))
        return out

    def _check_model(self, model: ModelDescriptor) -> None:
        if model.runtime_id != RUNTIME_ID or model.endpoint_id != self.endpoint.endpoint_id:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "modelo não pertence a este endpoint Ollama")

    def generate(self, model: ModelDescriptor, context: SubtaskContext, *, deadline: float,
                 cancel: CancelToken) -> Artifact:
        self._check_model(model)
        cancel.raise_if_cancelled()
        body = json.dumps({"model": model.model_id, "messages": context.to_messages(), "stream": True,
                           "options": {"temperature": self.temperature}}).encode("utf-8")
        parts: List[str] = []
        state = {"done": False, "error": None, "bad": False}

        def on_line(line: bytes) -> bool:
            if cancel.cancelled:
                return False
            if not line.strip():
                return True
            try:
                obj = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                state["bad"] = True
                return False
            if not isinstance(obj, Mapping):
                state["bad"] = True
                return False
            if obj.get("error"):
                state["error"] = str(obj["error"])
                return False
            msg = obj.get("message")
            if isinstance(msg, Mapping) and isinstance(msg.get("content"), str):
                parts.append(msg["content"])
            if obj.get("done") is True:
                state["done"] = True
                return False
            return True

        timeout_s = self._timeout(deadline)
        resp = call_cancellable(lambda: self.transport.request(
            "POST", self.base + "/api/chat", headers={"Content-Type": "application/json"}, body=body,
            timeout_s=timeout_s, cancel=cancel, max_bytes=self.max_response_bytes * 4, on_line=on_line),
            cancel=cancel, deadline=deadline, clock=self.clock)
        cancel.raise_if_cancelled()
        if resp.status != 200:
            raise _http_error(resp, "/api/chat")
        if state["error"]:
            raise _http_error(HttpResponse(500, {}, state["error"].encode()), "/api/chat")
        if state["bad"]:
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "Ollama: linha de stream inválida")
        if resp.truncated:
            raise HarnessError.of(ErrorCode.OUTPUT_TRUNCATED, "Ollama: resposta excedeu limite")
        if not state["done"]:
            raise HarnessError.of(ErrorCode.UNAVAILABLE, "Ollama: stream interrompido antes de done")
        text = "".join(parts)
        if len(text.encode("utf-8")) > self.max_response_bytes:
            raise HarnessError.of(ErrorCode.OUTPUT_TRUNCATED, "Ollama: resposta excedeu limite")
        return Artifact(text, "text/plain", ResultSource.LOCAL_SUBAGENT, model.model_id, context.request_id)

    # ClassifierBackend
    def complete(self, prompt: str, *, model_id: str, max_tokens: int, deadline: float,
                 cancel: CancelToken) -> str:
        if self.endpoint.models and model_id not in self.endpoint.models:
            raise HarnessError.of(ErrorCode.MODEL_NOT_FOUND, "modelo do classificador fora da allowlist")
        body = json.dumps({"model": model_id, "prompt": prompt, "stream": False, "format": "json",
                           "options": {"temperature": 0, "num_predict": max_tokens}}).encode("utf-8")
        timeout_s = self._timeout(deadline)
        resp = call_cancellable(lambda: self.transport.request(
            "POST", self.base + "/api/generate", headers={"Content-Type": "application/json"}, body=body,
            timeout_s=timeout_s, cancel=cancel, max_bytes=65536), cancel=cancel, deadline=deadline, clock=self.clock)
        if resp.status != 200:
            raise _http_error(resp, "/api/generate")
        data = _json(resp.body, "/api/generate")
        out = data.get("response") if isinstance(data, Mapping) else None
        if not isinstance(out, str):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "Ollama: campo response ausente")
        return out


__all__ = ["OllamaAdapter", "RUNTIME_ID", "call_cancellable"]
