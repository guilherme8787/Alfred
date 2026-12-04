"""Métricas de execução e consumo (QLT-02).

Collector injetado e thread-safe: contadores por origem/erro/sinal/ação,
histogramas de latência, tokens quando informados e custo com estado
``unknown`` explícito (custo ausente nunca vira zero). Labels passam por
allowlist de chaves e limite de cardinalidade; texto da tarefa jamais vira
label. Classificação (detector), recusas, escolhas e gerações são contadas
em séries separadas.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, Mapping, Optional, Tuple

ALLOWED_LABELS = frozenset({"source", "status", "signal", "action", "error_code", "kind", "runtime", "reason",
                            "provider", "phase", "validator", "level"})
OTHER = "other"

GENERATION = "generation_calls"
CLASSIFICATION = "classifier_calls"
REFUSALS = "refusal_assessments"
CHOICES = "choices"
CHOICES_REQUESTED = "choices_requested"


class InMemoryMetrics:
    """Implementa MetricsSink."""

    def __init__(self, *, max_values_per_label: int = 32, max_label_chars: int = 64) -> None:
        self.max_values = max_values_per_label
        self.max_chars = max_label_chars
        self._lock = threading.Lock()
        self._counters: Dict[str, Dict[Tuple[Tuple[str, str], ...], int]] = {}
        self._hist: Dict[str, Dict[Tuple[Tuple[str, str], ...], Dict[str, float]]] = {}
        self._label_values: Dict[str, set] = {}
        self._cost_known = 0.0
        self._cost_known_calls = 0
        self._cost_unknown_calls = 0
        self._tokens = 0
        self._tokens_unknown = 0
        self.dropped_labels = 0

    def _labels(self, labels: Optional[Mapping[str, Any]]) -> Tuple[Tuple[str, str], ...]:
        out = []
        for k, v in sorted((labels or {}).items()):
            if k not in ALLOWED_LABELS:
                self.dropped_labels += 1
                continue
            value = str(getattr(v, "value", v))[: self.max_chars]
            seen = self._label_values.setdefault(k, set())
            if value not in seen:
                if len(seen) >= self.max_values:
                    value = OTHER
                else:
                    seen.add(value)
            out.append((k, value))
        return tuple(out)

    def increment(self, name: str, labels: Optional[Mapping[str, str]] = None, value: int = 1) -> None:
        if value < 0:
            raise ValueError("contadores só crescem")
        with self._lock:
            key = self._labels(labels)
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0) + value

    def observe(self, name: str, value: float, labels: Optional[Mapping[str, str]] = None) -> None:
        with self._lock:
            key = self._labels(labels)
            h = self._hist.setdefault(name, {}).setdefault(key, {"count": 0, "sum": 0.0, "min": value, "max": value})
            h["count"] += 1
            h["sum"] += value
            h["min"] = min(h["min"], value)
            h["max"] = max(h["max"], value)

    def record_cost(self, usd: Optional[float], labels: Optional[Mapping[str, str]] = None) -> None:
        with self._lock:
            if usd is None:
                self._cost_unknown_calls += 1
            else:
                if usd < 0:
                    raise ValueError("custo negativo")
                self._cost_known += usd
                self._cost_known_calls += 1

    def record_tokens(self, count: Optional[int]) -> None:
        with self._lock:
            if count is None:
                self._tokens_unknown += 1
            else:
                self._tokens += int(count)

    # atalhos para séries separadas
    def count_generation(self, source: str) -> None:
        self.increment(GENERATION, {"source": source})

    def count_classification(self, provider: str) -> None:
        self.increment(CLASSIFICATION, {"provider": provider})

    def count_refusal(self, signal: str) -> None:
        self.increment(REFUSALS, {"signal": signal})

    def count_choice(self, action: str) -> None:
        self.increment(CHOICES, {"action": action})

    def counter(self, name: str, **labels: str) -> int:
        with self._lock:
            series = self._counters.get(name, {})
            want = tuple(sorted(labels.items()))
            if not labels:
                return sum(series.values())
            return sum(v for k, v in series.items() if all(item in k for item in want))

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            known = round(self._cost_known, 10)
            return {
                "counters": {n: {",".join(f"{k}={v}" for k, v in key) or "_": c for key, c in s.items()}
                             for n, s in self._counters.items()},
                "histograms": {n: {",".join(f"{k}={v}" for k, v in key) or "_": dict(h) for key, h in s.items()}
                               for n, s in self._hist.items()},
                "cost": {"known_usd": known, "known_calls": self._cost_known_calls,
                         "unknown_calls": self._cost_unknown_calls,
                         "total_usd": None if self._cost_unknown_calls else known,
                         "status": "unknown" if self._cost_unknown_calls else "known"},
                "tokens": {"total": self._tokens, "unknown_reports": self._tokens_unknown},
                "dropped_labels": self.dropped_labels,
            }


__all__ = ["InMemoryMetrics", "ALLOWED_LABELS", "GENERATION", "CLASSIFICATION", "REFUSALS", "CHOICES",
           "CHOICES_REQUESTED"]
