#!/usr/bin/env python3
"""Fakes para o smoke do app (T10): claude/codex falsos e um Ollama falso em loopback.

Imprime uma linha JSON com o ambiente a passar ao app e fica vivo até receber
EOF na entrada padrão. Nenhuma chamada real de IA.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(RAIZ / "harness"), str(RAIZ / "harness" / "src")]
from tests.fixtures.fake_cli import FakeCli  # noqa: E402
from tests.fixtures.fake_ollama import FakeOllama  # noqa: E402

d = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="alfred-fakes-"))
d.mkdir(parents=True, exist_ok=True)
claude, codex = FakeCli(d, "claude"), FakeCli(d, "codex")
ollama = FakeOllama()
ollama.sizes = {m: 1024 ** 3 for m in ollama.models}  # 2.3.1: o Ollama informa o tamanho (estimativa automática)
print(json.dumps({
    "dir": str(d),
    "fila_claude": str(claude.state / "queue.json"), "chamadas_claude": str(claude.state / "calls.jsonl"),
    "fila_codex": str(codex.state / "queue.json"),
    "env": {"ALFRED_CLAUDE": str(claude.path), "ALFRED_CODEX": str(codex.path), "ALFRED_OLLAMA": ollama.url},
}), flush=True)
sys.stdin.read()
ollama.close()
