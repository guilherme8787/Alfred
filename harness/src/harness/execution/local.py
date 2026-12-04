"""Executor local independente de runtime (EXC-03).

Recebe runtime e modelo já selecionados e um envelope já autorizado; faz
exatamente uma chamada de geração e devolve o artefato normalizado. Não faz
discovery nem retry (pertencem à orquestração) e nunca executa o código
gerado. Política bloqueada/ambígua ou falta de mandato => zero chamadas.
"""
from __future__ import annotations

import socket
from typing import Optional, Sequence

from harness.contracts.errors import ErrorCode, HarnessError, ResultSource
from harness.contracts.protocols import CancelToken, Clock, NullLogger, RuntimeAdapter, StructuredLogger, \
    SystemClock
from harness.contracts.result import Artifact, ModelDescriptor, SubtaskContext
from harness.execution.artifacts import normalize_artifact
from harness.execution.context import authorize_generation
from harness.execution.minimize import minimize_context


class LocalSubagentExecutor:
    """Implementa LocalExecutor."""

    def __init__(self, *, clock: Optional[Clock] = None, logger: Optional[StructuredLogger] = None,
                 allowed_keys: Optional[Sequence[str]] = None, max_data_chars: int = 32000,
                 max_output_bytes: int = 1_048_576) -> None:
        self.clock = clock or SystemClock()
        self.logger = logger or NullLogger()
        self.allowed_keys = allowed_keys
        self.max_data_chars = max_data_chars
        self.max_output_bytes = max_output_bytes

    def execute(self, runtime: RuntimeAdapter, model: ModelDescriptor, context: SubtaskContext, *,
                deadline: float, cancel: CancelToken) -> Artifact:
        cancel.raise_if_cancelled()
        authorize_generation(context)  # policy/ambíguo/sem mandato: zero chamadas
        minimized, report = minimize_context(context, allowed_keys=self.allowed_keys,
                                             max_data_chars=self.max_data_chars, logger=self.logger)
        if self.clock.monotonic() >= deadline:
            raise HarnessError.of(ErrorCode.TIMEOUT, "sem tempo para geração local")
        self.logger.log("local_generation_start", correlation_id=context.request_id, kind="generation",
                        runtime=model.runtime_id, model=model.model_id, redactions=report.redactions)
        try:
            raw = runtime.generate(model, minimized, deadline=deadline, cancel=cancel)
        except HarnessError:
            if cancel.cancelled:
                raise HarnessError.of(ErrorCode.CANCELLED, "geração local cancelada") from None
            raise
        except (socket.timeout, TimeoutError):
            raise HarnessError.of(ErrorCode.TIMEOUT, "runtime excedeu o deadline") from None
        except (ConnectionError, OSError) as exc:
            raise HarnessError.of(ErrorCode.UNAVAILABLE, f"runtime indisponível: {type(exc).__name__}") from None
        except Exception as exc:  # adapter defeituoso: erro normalizado, sem stack trace público
            raise HarnessError.of(ErrorCode.UNKNOWN, f"falha no runtime: {type(exc).__name__}") from None
        if cancel.cancelled:
            raise HarnessError.of(ErrorCode.CANCELLED, "geração local cancelada")
        if not isinstance(raw, Artifact):
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "runtime não retornou artefato")
        if raw.request_id != context.request_id:
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "artefato de outra solicitação")
        return normalize_artifact(raw.content, producer=ResultSource.LOCAL_SUBAGENT, model=model.model_id,
                                  request_id=context.request_id, media_type=raw.media_type,
                                  max_bytes=self.max_output_bytes)


__all__ = ["LocalSubagentExecutor"]
