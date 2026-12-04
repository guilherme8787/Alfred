"""Adapter vLLM (RTM-03): /v1/models e /v1/chat/completions.

IDs de modelo exatos (sem correspondência aproximada), capacidades declaradas
pelo operador (vLLM não as anuncia de forma confiável) e endpoint fixado na
allowlist local. Sobrecarga (429/503) é recuperável com Retry-After; modelo
inexistente é problema de setup.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Callable, List, Mapping, Optional, Sequence

from harness.contracts.config import RuntimeEndpoint, is_loopback_url
from harness.contracts.errors import ErrorCode, HarnessError, ResultSource, sanitize_text
from harness.contracts.protocols import CancelToken, Clock, HttpResponse, HttpTransport, SystemClock, \
    UrllibHttpTransport
from harness.contracts.result import Artifact, ModelDescriptor, SubtaskContext

RUNTIME_ID = "vllm"


def _call(fn: Callable[[], Any], cancel: CancelToken, deadline: float, clock: Clock) -> Any:
    box: dict = {}
    done = threading.Event()

    def worker() -> None:
        try:
            box["v"] = fn()
        except BaseException as exc:
            box["e"] = exc
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True).start()
    while not done.wait(0.02):
        if cancel.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "requisição cancelada")
        if clock.monotonic() >= deadline:
            raise HarnessError.of(ErrorCode.TIMEOUT, "deadline excedido aguardando vLLM")
    if "e" in box:
        raise box["e"]
    return box["v"]


def _retry_after(resp: HttpResponse) -> Optional[float]:
    value = resp.headers.get("retry-after") if resp.headers else None
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None


def classify_status(resp: HttpResponse, what: str) -> HarnessError:
    text = resp.body[:500].decode("utf-8", errors="replace").lower()
    if resp.status in (429, 503):
        return HarnessError.of(ErrorCode.RATE_LIMIT, f"vLLM sobrecarregado ({resp.status})",
                               retry_after_s=_retry_after(resp))
    if resp.status == 404 or "does not exist" in text or "model_not_found" in text:
        return HarnessError.of(ErrorCode.MODEL_NOT_FOUND, f"vLLM: modelo inexistente em {what}")
    if resp.status in (401, 403):
        return HarnessError.of(ErrorCode.AUTH_FAILED, "vLLM: não autorizado")
    if "out of memory" in text or "kv cache" in text and "insufficient" in text:
        return HarnessError.of(ErrorCode.RESOURCE_EXHAUSTED, "vLLM: memória insuficiente")
    if resp.status >= 500:
        return HarnessError.of(ErrorCode.UNAVAILABLE, f"vLLM: erro {resp.status}")
    return HarnessError.of(ErrorCode.UNKNOWN, f"vLLM: status {resp.status} em {what}")


class VLLMAdapter:
    runtime_id = RUNTIME_ID

    def __init__(self, endpoint: RuntimeEndpoint, transport: Optional[HttpTransport] = None,
                 clock: Optional[Clock] = None, env: Optional[Mapping[str, str]] = None,
                 capabilities: Optional[Mapping[str, Sequence[str]]] = None,
                 estimated_memory_mib: Optional[Mapping[str, int]] = None,
                 max_response_bytes: int = 1_048_576) -> None:
        if endpoint.runtime != RUNTIME_ID or not is_loopback_url(endpoint.base_url):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "endpoint vLLM inválido ou fora da allowlist local")
        self.endpoint = endpoint
        self.base = endpoint.base_url.rstrip("/")
        self.transport = transport or UrllibHttpTransport()
        self.clock = clock or SystemClock()
        self._env = os.environ if env is None else env
        self.capabilities = {k: tuple(v) for k, v in (capabilities or {}).items()}
        self.memory = dict(estimated_memory_mib or {})
        self.max_response_bytes = max_response_bytes

    def _headers(self) -> dict:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        key = self._env.get(self.endpoint.api_key_env) if self.endpoint.api_key_env else None
        if key:
            h["Authorization"] = "Bearer " + key
        return h

    def _request(self, method: str, path: str, body: Optional[dict], deadline: float, cancel: CancelToken,
                 max_bytes: int) -> HttpResponse:
        left = deadline - self.clock.monotonic()
        if left <= 0:
            raise HarnessError.of(ErrorCode.TIMEOUT, "vLLM: deadline excedido")
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        return _call(lambda: self.transport.request(method, self.base + path, headers=self._headers(),
                                                    body=payload, timeout_s=left, cancel=cancel,
                                                    max_bytes=max_bytes), cancel, deadline, self.clock)

    def list_models(self, *, deadline: float) -> List[ModelDescriptor]:
        resp = self._request("GET", "/v1/models", None, deadline, CancelToken(), 4 << 20)
        if resp.status != 200:
            raise classify_status(resp, "/v1/models")
        try:
            data = json.loads(resp.body.decode("utf-8")).get("data")
        except (UnicodeDecodeError, ValueError, AttributeError):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "vLLM: JSON inválido em /v1/models") from None
        if not isinstance(data, list):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "vLLM: campo data ausente")
        allow = set(self.endpoint.models)
        out = []
        for m in data:
            if not isinstance(m, Mapping) or not isinstance(m.get("id"), str) or not m["id"]:
                continue
            mid = m["id"]
            if allow and mid not in allow:
                continue
            ctx = m.get("max_model_len")
            out.append(ModelDescriptor(RUNTIME_ID, self.endpoint.endpoint_id, mid, self.capabilities.get(mid, ()),
                                       ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None,
                                       None, self.memory.get(mid)))
        return out

    def generate(self, model: ModelDescriptor, context: SubtaskContext, *, deadline: float,
                 cancel: CancelToken) -> Artifact:
        if model.runtime_id != RUNTIME_ID or model.endpoint_id != self.endpoint.endpoint_id:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "modelo não pertence a este endpoint vLLM")
        if self.endpoint.models and model.model_id not in self.endpoint.models:
            raise HarnessError.of(ErrorCode.MODEL_NOT_FOUND, "modelo fora da allowlist do operador")
        cancel.raise_if_cancelled()
        body = {"model": model.model_id, "messages": context.to_messages(), "temperature": 0, "stream": False}
        resp = self._request("POST", "/v1/chat/completions", body, deadline, cancel, self.max_response_bytes * 2)
        cancel.raise_if_cancelled()
        if resp.status != 200:
            raise classify_status(resp, "/v1/chat/completions")
        if resp.truncated:
            raise HarnessError.of(ErrorCode.OUTPUT_TRUNCATED, "vLLM: resposta excedeu limite")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            choice = data["choices"][0]
            message = choice["message"]
        except (UnicodeDecodeError, ValueError, KeyError, IndexError, TypeError):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "vLLM: resposta malformada") from None
        if choice.get("finish_reason") == "content_filter" or (isinstance(message.get("refusal"), str)
                                                                and message["refusal"].strip()):
            raise HarnessError.of(ErrorCode.PROVIDER_REFUSAL,
                                  sanitize_text(message.get("refusal") or "recusa estruturada do runtime"))
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "vLLM: conteúdo vazio")
        if data.get("model") not in (None, model.model_id):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "vLLM: resposta de modelo diferente do solicitado")
        return Artifact(content, "text/plain", ResultSource.LOCAL_SUBAGENT, model.model_id, context.request_id)


__all__ = ["VLLMAdapter", "RUNTIME_ID", "classify_status"]
