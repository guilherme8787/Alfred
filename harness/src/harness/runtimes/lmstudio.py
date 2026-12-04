"""Adapter LM Studio (RTM-02): API compatível OpenAI com negociação de recursos.

Discovery tenta ``/api/v0/models`` (metadados declarados pelo LM Studio:
tipo, contexto máximo, quantização, capacidades) e, se indisponível, usa
``/v1/models`` sem supor capacidades (ficam desconhecidas). Geração via
``/v1/chat/completions`` sem streaming. Chave de API, quando houver, vem da
variável de ambiente nomeada pelo operador e nunca aparece em log ou erro.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Callable, List, Mapping, Optional

from harness.contracts.config import RuntimeEndpoint, is_loopback_url
from harness.contracts.errors import ErrorCode, HarnessError, ResultSource, sanitize_text
from harness.contracts.protocols import CancelToken, Clock, HttpResponse, HttpTransport, NullLogger, \
    StructuredLogger, SystemClock, UrllibHttpTransport
from harness.contracts.result import Artifact, ModelDescriptor, SubtaskContext

RUNTIME_ID = "lmstudio"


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
            raise HarnessError.of(ErrorCode.TIMEOUT, "deadline excedido aguardando LM Studio")
    if "e" in box:
        raise box["e"]
    return box["v"]


def _status_error(resp: HttpResponse, what: str) -> HarnessError:
    if resp.status == 401 or resp.status == 403:
        return HarnessError.of(ErrorCode.AUTH_FAILED, f"LM Studio: não autorizado em {what}")
    if resp.status == 404:
        return HarnessError.of(ErrorCode.MODEL_NOT_FOUND if "chat" in what else ErrorCode.SETUP_REQUIRED,
                               f"LM Studio: recurso inexistente em {what}")
    if resp.status == 429:
        return HarnessError.of(ErrorCode.RATE_LIMIT, "LM Studio: sobrecarga")
    if resp.status >= 500:
        return HarnessError.of(ErrorCode.UNAVAILABLE, f"LM Studio: erro {resp.status}")
    return HarnessError.of(ErrorCode.UNKNOWN, f"LM Studio: status {resp.status} em {what}")


def _json(resp: HttpResponse, what: str) -> Any:
    try:
        return json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, f"LM Studio: JSON inválido em {what}") from None


class LMStudioAdapter:
    runtime_id = RUNTIME_ID

    def __init__(self, endpoint: RuntimeEndpoint, transport: Optional[HttpTransport] = None,
                 clock: Optional[Clock] = None, env: Optional[Mapping[str, str]] = None,
                 logger: Optional[StructuredLogger] = None, max_response_bytes: int = 1_048_576) -> None:
        if endpoint.runtime != RUNTIME_ID or not is_loopback_url(endpoint.base_url):
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "endpoint LM Studio inválido ou fora da allowlist local")
        self.endpoint = endpoint
        self.base = endpoint.base_url.rstrip("/")
        self.transport = transport or UrllibHttpTransport()
        self.clock = clock or SystemClock()
        self._env = os.environ if env is None else env
        self.logger = logger or NullLogger()
        self.max_response_bytes = max_response_bytes

    def _headers(self) -> dict:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.endpoint.api_key_env:
            key = self._env.get(self.endpoint.api_key_env)
            if key:
                h["Authorization"] = "Bearer " + key
        return h

    def _request(self, method: str, path: str, body: Optional[dict], deadline: float, cancel: CancelToken,
                 max_bytes: int) -> HttpResponse:
        left = deadline - self.clock.monotonic()
        if left <= 0:
            raise HarnessError.of(ErrorCode.TIMEOUT, "LM Studio: deadline excedido")
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        self.logger.log("runtime_request", correlation_id="-", runtime=RUNTIME_ID,
                        endpoint_id=self.endpoint.endpoint_id, path=path)
        return _call(lambda: self.transport.request(method, self.base + path, headers=self._headers(), body=payload,
                                                    timeout_s=left, cancel=cancel, max_bytes=max_bytes),
                     cancel, deadline, self.clock)

    def list_models(self, *, deadline: float) -> List[ModelDescriptor]:
        cancel = CancelToken()
        allow = set(self.endpoint.models)
        resp = self._request("GET", "/api/v0/models", None, deadline, cancel, 4 << 20)
        if resp.status == 200:
            data = _json(resp, "/api/v0/models").get("data", [])
            out = []
            for m in data if isinstance(data, list) else []:
                if not isinstance(m, Mapping) or not isinstance(m.get("id"), str):
                    continue
                if m.get("type") not in (None, "llm", "vlm") or (allow and m["id"] not in allow):
                    continue  # embeddings não geram texto
                caps = tuple(c for c in m.get("capabilities", []) if isinstance(c, str)) \
                    if isinstance(m.get("capabilities"), list) else ()
                if m.get("type") == "vlm":
                    caps = tuple(sorted(set(caps) | {"vision"}))
                ctx = m.get("max_context_length")
                quant = m.get("quantization")
                out.append(ModelDescriptor(RUNTIME_ID, self.endpoint.endpoint_id, m["id"], caps,
                                           ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None,
                                           quant if isinstance(quant, str) and quant else None, None))
            return out
        if resp.status not in (404, 405):
            raise _status_error(resp, "/api/v0/models")
        resp = self._request("GET", "/v1/models", None, deadline, cancel, 4 << 20)
        if resp.status != 200:
            raise _status_error(resp, "/v1/models")
        data = _json(resp, "/v1/models").get("data")
        if not isinstance(data, list):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "LM Studio: campo data ausente")
        return [ModelDescriptor(RUNTIME_ID, self.endpoint.endpoint_id, m["id"])
                for m in data if isinstance(m, Mapping) and isinstance(m.get("id"), str)
                and "embed" not in m["id"].lower() and (not allow or m["id"] in allow)]

    def generate(self, model: ModelDescriptor, context: SubtaskContext, *, deadline: float,
                 cancel: CancelToken) -> Artifact:
        if model.runtime_id != RUNTIME_ID or model.endpoint_id != self.endpoint.endpoint_id:
            raise HarnessError.of(ErrorCode.INVALID_CONFIG, "modelo não pertence a este endpoint LM Studio")
        cancel.raise_if_cancelled()
        body = {"model": model.model_id, "messages": context.to_messages(), "temperature": 0, "stream": False}
        resp = self._request("POST", "/v1/chat/completions", body, deadline, cancel, self.max_response_bytes * 2)
        cancel.raise_if_cancelled()
        if resp.status != 200:
            raise _status_error(resp, "/v1/chat/completions")
        if resp.truncated:
            raise HarnessError.of(ErrorCode.OUTPUT_TRUNCATED, "LM Studio: resposta excedeu limite")
        data = _json(resp, "/v1/chat/completions")
        try:
            choice = data["choices"][0]
            message = choice.get("message") or {}
        except (KeyError, IndexError, TypeError, AttributeError):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "LM Studio: resposta sem choices") from None
        if choice.get("finish_reason") == "content_filter" or (isinstance(message.get("refusal"), str)
                                                                and message["refusal"].strip()):
            raise HarnessError.of(ErrorCode.PROVIDER_REFUSAL,
                                  sanitize_text(message.get("refusal") or "recusa estruturada do runtime"))
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "LM Studio: conteúdo vazio")
        return Artifact(content, "text/plain", ResultSource.LOCAL_SUBAGENT, model.model_id, context.request_id)


__all__ = ["LMStudioAdapter", "RUNTIME_ID"]
