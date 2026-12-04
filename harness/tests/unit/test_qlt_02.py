"""QLT-02: métricas de execução e consumo."""
import json
import threading
import unittest

from harness.contracts.protocols import MetricsSink
from harness.telemetry.metrics import CHOICES, CLASSIFICATION, GENERATION, REFUSALS, InMemoryMetrics

TASK = "Resuma o relatório confidencial do cliente ACME"


class MetricsTest(unittest.TestCase):
    def test_calls_counted_once(self):
        m = InMemoryMetrics()
        self.assertIsInstance(m, MetricsSink)
        m.count_generation("frontier_cli")
        m.count_generation("local_subagent")
        m.count_generation("local_subagent")
        self.assertEqual(m.counter(GENERATION), 3)
        self.assertEqual(m.counter(GENERATION, source="local_subagent"), 2)
        self.assertEqual(m.counter(GENERATION, source="decision_engine"), 0)

    def test_unknown_cost_not_zero(self):
        m = InMemoryMetrics()
        m.record_cost(0.02)
        m.record_cost(None)
        snap = m.snapshot()["cost"]
        self.assertIsNone(snap["total_usd"])
        self.assertEqual((snap["status"], snap["unknown_calls"], snap["known_usd"]), ("unknown", 1, 0.02))
        only_known = InMemoryMetrics()
        only_known.record_cost(0.0)
        self.assertEqual(only_known.snapshot()["cost"]["total_usd"], 0.0)
        self.assertEqual(InMemoryMetrics().snapshot()["cost"]["status"], "known")
        m.record_tokens(None)
        m.record_tokens(120)
        self.assertEqual(m.snapshot()["tokens"], {"total": 120, "unknown_reports": 1})

    def test_concurrent_increments(self):
        m = InMemoryMetrics()

        def work():
            for _ in range(500):
                m.increment("requests", {"status": "success"})
                m.observe("latency_ms", 5.0, {"source": "frontier_cli"})
        ts = [threading.Thread(target=work) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(m.counter("requests"), 4000)
        self.assertEqual(m.snapshot()["histograms"]["latency_ms"]["source=frontier_cli"]["count"], 4000)

    def test_no_subtask_label_and_bounded_cardinality(self):
        m = InMemoryMetrics(max_values_per_label=3)
        m.increment("requests", {"subtask": TASK, "prompt": TASK, "status": "success"})
        self.assertNotIn(TASK, json.dumps(m.snapshot()))
        self.assertEqual(m.dropped_labels, 2)
        for i in range(10):
            m.increment("errors", {"error_code": f"code_{i}"})
        keys = set(m.snapshot()["counters"]["errors"])
        self.assertEqual(len(keys), 4)
        self.assertIn("error_code=other", keys)

    def test_separate_series(self):
        m = InMemoryMetrics()
        m.count_classification("claude")
        m.count_refusal("detected")
        m.count_refusal("uncertain")
        m.count_choice("consult_other")
        m.count_generation("frontier_cli")
        snap = m.snapshot()["counters"]
        self.assertEqual(set(snap), {CLASSIFICATION, REFUSALS, CHOICES, GENERATION})
        self.assertEqual(m.counter(REFUSALS), 2)
        self.assertEqual(m.counter(GENERATION), 1)  # classificação/recusa/escolha não contam como geração
        with self.assertRaises(ValueError):
            m.increment("x", value=-1)


if __name__ == "__main__":
    unittest.main()
