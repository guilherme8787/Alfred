"""Normalização de respostas em artefatos (EXC-04).

Artefato = texto + media type + proveniência (producer, model, request_id).
O conteúdo é dado, nunca comando: nada aqui executa, importa ou avalia.
Fences Markdown só são removidas quando o chamador permite explicitamente e
existe exatamente um bloco; com vários blocos não há escolha arbitrária.
"""
from __future__ import annotations

import dataclasses
import re
from typing import List, Optional, Tuple

from harness.contracts.errors import ErrorCode, HarnessError, ResultSource, ValidatorMode
from harness.contracts.result import Artifact

MEDIA_TYPES = {
    ValidatorMode.JSON: "application/json",
    ValidatorMode.PYTHON: "text/x-python",
    ValidatorMode.BASH: "text/x-shellscript",
    ValidatorMode.NONE: "text/plain",
    ValidatorMode.CUSTOM: "text/plain",
}
_FENCE = re.compile(r"(?ms)^[ \t]*```([\w+#.\-]*)[ \t]*\r?\n(.*?)\r?\n[ \t]*```[ \t]*$")


def find_fences(text: str) -> List[Tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in _FENCE.finditer(text)]


def normalize_artifact(raw: Optional[str], *, producer: ResultSource, model: Optional[str], request_id: str,
                       media_type: str = "text/plain", strip_fence: bool = False,
                       max_bytes: Optional[int] = None) -> Artifact:
    if raw is None or not isinstance(raw, str):
        raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "resposta ausente")
    if not raw.strip():
        raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "resposta vazia")
    if max_bytes is not None and len(raw.encode("utf-8")) > max_bytes:
        raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "artefato excede max_output_bytes")
    content = raw
    if strip_fence:
        blocks = find_fences(raw)
        if len(blocks) > 1:
            raise HarnessError.of(ErrorCode.INVALID_ARTIFACT,
                                  f"{len(blocks)} blocos de código; ambíguo, nenhum escolhido arbitrariamente")
        if len(blocks) == 1:
            content = blocks[0][1]
            if not content.strip():
                raise HarnessError.of(ErrorCode.INVALID_ARTIFACT, "bloco de código vazio")
    return Artifact(content, media_type, ResultSource(producer), model, request_id)


def for_validator(artifact: Artifact, mode: ValidatorMode, *, strip_fence: bool = True,
                  max_bytes: Optional[int] = None) -> Artifact:
    """Prepara artefato para o validador do modo (media type; fence só se permitido)."""
    mode = ValidatorMode(mode)
    allow_strip = strip_fence and mode in (ValidatorMode.JSON, ValidatorMode.PYTHON, ValidatorMode.BASH)
    return normalize_artifact(artifact.content, producer=artifact.producer, model=artifact.model,
                              request_id=artifact.request_id, media_type=MEDIA_TYPES[mode],
                              strip_fence=allow_strip, max_bytes=max_bytes)


__all__ = ["normalize_artifact", "for_validator", "find_fences", "MEDIA_TYPES"]
