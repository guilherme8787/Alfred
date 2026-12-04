"""QLT-01: logs JSON, correlação, canários e trilha de escolha."""
import io
import json
import unittest

from harness.contracts.errors import ErrorCode, HarnessError
from harness.contracts.protocols import ManualClock, StructuredLogger
from harness.telemetry.logging import JsonLogger

CANARY = "sk-canaryLOG000111222333"
QUESTION = "Qual a opinião sobre o governo do país X?"


class LoggingTest(unittest.TestCase):
    def setUp(self):
        self.buf = io.StringIO()
        self.clock = ManualClock()
        self.logger = JsonLogger(self.buf, self.clock)

    def lines(self):
        return [json.loads(line) for line in self.buf.getvalue().splitlines()]

    def test_each_line_parses(self):
        self.assertIsInstance(self.logger, StructuredLogger)
        self.logger.log("request_received", correlation_id="r1", kind="request", cli="claude")
        self.logger.log("request_finished", correlation_id="r1", status="success", duration_ms=12, valid=True)
        out = self.lines()
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["ts"], "2026-12-04T12:00:00Z")
        self.assertEqual(out[1]["duration_ms"], 12)

    def test_correlation_across_phases(self):
        for phase in ("frontier", "classify", "validate"):
            with self.logger.phase(phase, correlation_id="req-42"):
                self.clock.advance(0.25)
        out = self.lines()
        self.assertEqual({o["correlation_id"] for o in out}, {"req-42"})
        self.assertEqual([o["phase"] for o in out], ["frontier", "classify", "validate"])
        self.assertTrue(all(o["duration_ms"] == 250 for o in out))

    def test_secret_canaries_and_sensitive_fields_absent(self):
        self.logger.log("x", correlation_id="r", prompt=QUESTION, output="saída " + CANARY, subtask=QUESTION,
                        api_key=CANARY, authorization="Bearer " + CANARY, argv=["claude", CANARY],
                        message="falhou token=" + CANARY, model="qwen")
        raw = self.buf.getvalue()
        self.assertNotIn(CANARY, raw)
        self.assertNotIn(QUESTION, raw)
        rec = self.lines()[0]
        self.assertEqual(rec["dropped_fields"], 6)
        self.assertEqual(rec["model"], "qwen")

    def test_exceptions_sanitized_without_stack(self):
        try:
            raise HarnessError.of(ErrorCode.AUTH_FAILED, "api_key=" + CANARY)
        except HarnessError as exc:
            self.logger.log_exception("frontier_error", exc, correlation_id="r")
        try:
            raise ValueError("password=" + CANARY)
        except ValueError as exc:
            self.logger.log_exception("boom", exc, correlation_id="r")
        raw = self.buf.getvalue()
        self.assertNotIn(CANARY, raw)
        self.assertNotIn("Traceback", raw)
        recs = self.lines()
        self.assertEqual((recs[0]["error_code"], recs[1]["error_type"]), ("auth_failed", "ValueError"))

    def test_choice_trail_and_detector_vs_generation(self):
        self.logger.log("refusal_assessed", correlation_id="r1", kind="detector", provider_id="claude",
                        signal="detected", evidence_code="structured_refusal", question=QUESTION)
        self.logger.log("awaiting_user_choice", correlation_id="r1", kind="choice", choice_id="ch-1", targets=2)
        self.logger.log("user_choice", correlation_id="r1", kind="choice", choice_id="ch-1", action="consult_other",
                        target_id="codex", actor_token="tok-" + CANARY)
        self.logger.log("generation", correlation_id="r1.ch-1", kind="generation", parent_request_id="r1",
                        source="frontier_cli")
        recs = self.lines()
        self.assertEqual([r["kind"] for r in recs], ["detector", "choice", "choice", "generation"])
        self.assertEqual((recs[2]["choice_id"], recs[2]["target_id"]), ("ch-1", "codex"))
        raw = self.buf.getvalue()
        self.assertNotIn(QUESTION, raw)
        self.assertNotIn(CANARY, raw)
        self.logger.log("x", correlation_id="r", kind="inventado")
        self.assertEqual(self.lines()[-1]["kind"], "other")


if __name__ == "__main__":
    unittest.main()
