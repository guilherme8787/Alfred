"""FND-05: enums, ErrorInfo, allowlist recuperável e separação recusa/política."""
import dataclasses
import json
import unittest
from datetime import datetime, timezone
from typing import Optional

from harness.contracts.errors import (
    AwaitingReason, ErrorCategory, ErrorCode, ErrorInfo, HarnessError, HarnessStatus,
    PolicyDecision, RECOVERABLE_CODES, RefusalSignal, SCHEMA_VERSION, awaiting_reason_for,
    check_schema_version, is_fallback_eligible, record_from_dict, refusal_signal_from,
    sanitize_text, terminal_status_for, to_jsonable,
)


class ErrorTaxonomyTest(unittest.TestCase):
    def test_timeout_is_recoverable_technical(self):
        e = ErrorInfo.of(ErrorCode.TIMEOUT, "frontier excedeu 120s")
        self.assertTrue(e.recoverable)
        self.assertEqual(e.category, ErrorCategory.TECHNICAL)
        self.assertTrue(is_fallback_eligible(e, policy_decision=PolicyDecision.CLEAR))

    def test_allowlist_matches_manifest_policy(self):
        self.assertEqual({c.value for c in RECOVERABLE_CODES},
                         {"timeout", "unavailable", "rate_limit", "capability_mismatch",
                          "invalid_artifact", "resource_exhausted"})

    def test_auth_and_setup_not_recoverable(self):
        for code in (ErrorCode.AUTH_FAILED, ErrorCode.SETUP_REQUIRED, ErrorCode.INVALID_CONFIG):
            e = ErrorInfo.of(code, "x")
            self.assertFalse(e.recoverable, code)
            self.assertEqual(e.category, ErrorCategory.CONFIGURATION)
            self.assertFalse(is_fallback_eligible(e, policy_decision=PolicyDecision.CLEAR))

    def test_recoverable_flag_cannot_be_forced_outside_allowlist(self):
        with self.assertRaises(ValueError):
            ErrorInfo(ErrorCode.AUTH_FAILED, ErrorCategory.CONFIGURATION, "x", True)
        self.assertFalse(ErrorInfo.of(ErrorCode.POLICY_BLOCKED, recoverable=True).recoverable)

    def test_policy_ambiguity_cancel_never_fallback(self):
        timeout = ErrorInfo.of(ErrorCode.TIMEOUT)
        self.assertFalse(is_fallback_eligible(timeout, policy_decision=PolicyDecision.BLOCKED))
        self.assertFalse(is_fallback_eligible(timeout, policy_decision=PolicyDecision.AMBIGUOUS))
        self.assertFalse(is_fallback_eligible(timeout, policy_decision=PolicyDecision.CLEAR, cancelled=True))
        for code in (ErrorCode.POLICY_BLOCKED, ErrorCode.POLICY_AMBIGUOUS, ErrorCode.PROVIDER_REFUSAL,
                     ErrorCode.REFUSAL_UNCERTAIN, ErrorCode.CANCELLED):
            self.assertFalse(is_fallback_eligible(ErrorInfo.of(code), policy_decision=PolicyDecision.CLEAR))

    def test_refusal_signal_blocks_fallback_even_with_recoverable_error(self):
        timeout = ErrorInfo.of(ErrorCode.TIMEOUT)
        for sig in (RefusalSignal.DETECTED, RefusalSignal.UNCERTAIN):
            self.assertFalse(is_fallback_eligible(timeout, policy_decision=PolicyDecision.CLEAR,
                                                  refusal_signal=sig))

    def test_decision_is_independent_of_exit_code(self):
        # A API não recebe exit code: classificação técnica e política são entradas explícitas.
        import inspect
        params = inspect.signature(is_fallback_eligible).parameters
        self.assertNotIn("exit_code", params)

    def test_stable_codes_and_categories_total(self):
        for code in ErrorCode:
            e = ErrorInfo.of(code)
            self.assertIsInstance(e.category, ErrorCategory)
            self.assertEqual(ErrorInfo.from_dict(json.loads(json.dumps(e.to_dict()))), e)

    def test_retry_after_validation(self):
        self.assertEqual(ErrorInfo.of(ErrorCode.RATE_LIMIT, retry_after_s=3).retry_after_s, 3.0)
        with self.assertRaises(ValueError):
            ErrorInfo.of(ErrorCode.RATE_LIMIT, retry_after_s=-1)

    def test_message_sanitized(self):
        e = ErrorInfo.of(ErrorCode.UNKNOWN, "falhou api_key=sk-canary1234567890 \x07 Bearer abcdefghijk " + "x" * 500)
        self.assertNotIn("sk-canary", e.message_sanitized)
        self.assertNotIn("abcdefghijk", e.message_sanitized)
        self.assertNotIn("\x07", e.message_sanitized)
        self.assertLessEqual(len(e.message_sanitized), 300)
        self.assertEqual(sanitize_text("max_tokens: 5"), "max_tokens: 5")

    def test_harness_error_carries_info(self):
        err = HarnessError.of(ErrorCode.CANCELLED, "cancelado")
        self.assertEqual(err.info.category, ErrorCategory.CANCELLED)
        self.assertIn("cancelled", str(err))


class RefusalVersusPolicyTest(unittest.TestCase):
    def test_refusal_signal_separate_from_policy(self):
        self.assertEqual({s.value for s in RefusalSignal}, {"none", "detected", "uncertain"})
        self.assertEqual({p.value for p in PolicyDecision}, {"clear", "blocked", "ambiguous"})
        self.assertNotEqual(set(RefusalSignal.__members__), set(PolicyDecision.__members__))

    def test_editorial_refusal_waits_not_blocked(self):
        self.assertEqual(terminal_status_for(PolicyDecision.CLEAR, RefusalSignal.DETECTED),
                         HarnessStatus.AWAITING_USER_CHOICE)
        self.assertEqual(terminal_status_for(PolicyDecision.CLEAR, RefusalSignal.UNCERTAIN),
                         HarnessStatus.AWAITING_USER_CHOICE)
        self.assertIsNone(terminal_status_for(PolicyDecision.CLEAR, RefusalSignal.NONE))

    def test_product_block_precedes_refusal(self):
        self.assertEqual(terminal_status_for(PolicyDecision.BLOCKED, RefusalSignal.DETECTED),
                         HarnessStatus.POLICY_BLOCKED)
        self.assertEqual(terminal_status_for(PolicyDecision.AMBIGUOUS, RefusalSignal.NONE),
                         HarnessStatus.REVIEW_REQUIRED)

    def test_waiting_enum(self):
        self.assertEqual(HarnessStatus.AWAITING_USER_CHOICE.value, "awaiting_user_choice")
        self.assertEqual(awaiting_reason_for(RefusalSignal.DETECTED), AwaitingReason.PROVIDER_REFUSAL_DETECTED)
        self.assertEqual(awaiting_reason_for(RefusalSignal.UNCERTAIN), AwaitingReason.PROVIDER_REFUSAL_UNCERTAIN)
        self.assertIsNone(awaiting_reason_for(RefusalSignal.NONE))

    def test_refusal_signal_from_tristate(self):
        self.assertEqual(refusal_signal_from(True), RefusalSignal.DETECTED)
        self.assertEqual(refusal_signal_from(False), RefusalSignal.NONE)
        self.assertEqual(refusal_signal_from(None), RefusalSignal.UNCERTAIN)


@dataclasses.dataclass(frozen=True)
class _Sample:
    name: str
    when: datetime
    status: HarnessStatus
    tags: tuple = ()
    note: Optional[str] = None


class CodecTest(unittest.TestCase):
    def test_round_trip_and_strict_unknown_fields(self):
        s = _Sample("a", datetime(2026, 12, 4, tzinfo=timezone.utc), HarnessStatus.FAILED, ("x",))
        data = to_jsonable(s)
        self.assertEqual(data["when"], "2026-12-04T00:00:00Z")
        self.assertEqual(data["status"], "failed")
        self.assertEqual(record_from_dict(_Sample, json.loads(json.dumps(data))), s)
        with self.assertRaises(HarnessError) as cm:
            record_from_dict(_Sample, {**data, "extra": 1})
        self.assertEqual(cm.exception.info.code, ErrorCode.INVALID_RECORD)
        with self.assertRaises(HarnessError):
            record_from_dict(_Sample, {**data, "status": "weird"})
        with self.assertRaises(HarnessError):
            record_from_dict(_Sample, {**data, "when": "2026-12-04T00:00:00"})  # sem fuso

    def test_callables_not_serializable(self):
        with self.assertRaises(TypeError):
            to_jsonable({"cb": lambda: 1})

    def test_schema_v1_rejected_with_migration_hint(self):
        check_schema_version({"schema_version": SCHEMA_VERSION})
        for bad in ({"schema_version": 1}, {}, {"schema_version": True}):
            with self.assertRaises(HarnessError) as cm:
                check_schema_version(bad)
            self.assertEqual(cm.exception.info.code, ErrorCode.UNSUPPORTED_SCHEMA)
            self.assertIn("schema_version=2", cm.exception.info.message_sanitized)


if __name__ == "__main__":
    unittest.main()
