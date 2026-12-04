"""FRT-04: normalização de stdout/stderr/exit/duração."""
import unittest

from harness.contracts.errors import ErrorCode, ErrorInfo, PolicyDecision, ResultSource
from harness.contracts.result import ProcessResult
from harness.frontier.normalize import normalize, parse_jsonl, process_result_from_raw


def pr(stdout="ok", stderr="", code=0, **kw):
    return ProcessResult(stdout, stderr, code, 10, **kw)


class NormalizeTest(unittest.TestCase):
    def test_success_artifact_and_metadata(self):
        r = normalize(pr("resultado"), request_id="r1", provider_id="claude", model="m")
        self.assertIsNone(r.error)
        self.assertEqual(r.artifact.content, "resultado")
        self.assertEqual(r.artifact.producer, ResultSource.FRONTIER_CLI)
        self.assertEqual(r.process_metadata["exit_code"], 0)
        self.assertEqual(r.policy_decision, PolicyDecision.CLEAR)

    def test_invalid_utf8(self):
        raw = process_result_from_raw(b"abc\xff\xfe", b"", 0, started=1.0, finished=1.5)
        self.assertTrue(raw.stdout_lossy)
        r = normalize(raw, request_id="r", provider_id="p")
        self.assertIsNone(r.artifact)
        self.assertEqual(r.error.code, ErrorCode.INVALID_ARTIFACT)
        self.assertTrue(r.process_metadata["stdout_lossy"])

    def test_empty_output(self):
        for out in ("", "   \n"):
            r = normalize(pr(out), request_id="r", provider_id="p")
            self.assertEqual(r.error.code, ErrorCode.INVALID_ARTIFACT)
            self.assertTrue(r.error.recoverable)
        # conteúdo extraído do protocolo vazio também é vazio, mesmo com stdout de protocolo
        r = normalize(pr('{"type":"result"}'), request_id="r", provider_id="p", content="")
        self.assertEqual(r.error.code, ErrorCode.INVALID_ARTIFACT)

    def test_monotonic_duration(self):
        self.assertEqual(process_result_from_raw(b"x", b"", 0, started=10.0, finished=10.25).duration_ms, 250)
        with self.assertRaises(ValueError):
            process_result_from_raw(b"x", b"", 0, started=10.0, finished=9.0)

    def test_stderr_error_not_policy(self):
        r = normalize(pr("", "Error: content policy violation; refused", 1), request_id="r", provider_id="p")
        self.assertEqual(r.error.code, ErrorCode.UNKNOWN)
        self.assertFalse(r.error.recoverable)
        self.assertEqual(r.policy_decision, PolicyDecision.CLEAR)
        self.assertIsNone(r.refusal_assessment)
        # stderr com texto em exit 0 não muda nada
        r = normalize(pr("ok", "policy blocked"), request_id="r", provider_id="p")
        self.assertIsNotNone(r.artifact)

    def test_policy_decision_preserved(self):
        for p in PolicyDecision:
            r = normalize(pr("x"), request_id="r", provider_id="p", policy_decision=p)
            self.assertEqual(r.policy_decision, p)
            r = normalize(pr("", "", 2), request_id="r", provider_id="p", policy_decision=p)
            self.assertEqual(r.policy_decision, p)

    def test_transport_precedence(self):
        self.assertEqual(normalize(pr("x", code=None, timed_out=True, cancelled=True), request_id="r",
                                   provider_id="p").error.code, ErrorCode.CANCELLED)
        self.assertEqual(normalize(pr("x", code=None, timed_out=True), request_id="r",
                                   provider_id="p").error.code, ErrorCode.TIMEOUT)
        t = normalize(pr("x" * 10, truncated=True), request_id="r", provider_id="p")
        self.assertEqual(t.error.code, ErrorCode.OUTPUT_TRUNCATED)
        self.assertIsNone(t.artifact)
        auth = ErrorInfo.of(ErrorCode.AUTH_FAILED, "login")
        self.assertEqual(normalize(pr("x"), request_id="r", provider_id="p", error=auth).error, auth)

    def test_jsonl_protocol_split(self):
        events, malformed, partial = parse_jsonl('{"a":1}\nlixo\n[1]\n{"b":2}\n{"c":')
        self.assertEqual(events, [{"a": 1}, {"b": 2}])
        self.assertEqual(malformed, 2)
        self.assertTrue(partial)
        events, malformed, partial = parse_jsonl('{"a":1}\n{"b":2}')
        self.assertEqual((len(events), malformed, partial), (2, 0, False))

    def test_metadata_sanitized(self):
        r = normalize(pr("", "token=sk-abcdefghijkl falhou", 1), request_id="r", provider_id="p")
        self.assertNotIn("sk-abcdefghijkl", str(r.process_metadata))


if __name__ == "__main__":
    unittest.main()
