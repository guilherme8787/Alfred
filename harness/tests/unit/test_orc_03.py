"""ORC-03: hook do decisor, no máximo uma vez, nunca para política/recusa."""
import unittest
from datetime import datetime, timezone

from harness.contracts.errors import (
    ChoiceAction, ErrorCode, ErrorInfo, HarnessError, PolicyDecision, RefusalSignal, ResultSource, ValidationLevel,
)
from harness.contracts.protocols import CancelToken, ManualClock
from harness.contracts.result import (
    Artifact, DecisionRequest, DecisionResponse, SubtaskContext, UserChoice, ValidationReport,
)
from harness.orchestration.decision_engine import DecisionHookRunner
from harness.orchestration.retry import ExecutionBudget


def ctx(policy=PolicyDecision.CLEAR):
    return SubtaskContext("r1", "t", "d", ("c",), {"generation": True}, policy)


def req(policy=PolicyDecision.CLEAR):
    return DecisionRequest(ctx(policy), None, (ErrorInfo.of(ErrorCode.INVALID_ARTIFACT),), 3, 10.0, policy)


class Hook:
    def __init__(self, response=None, exc=None, clock=None, delay=0):
        self.response, self.exc, self.clock, self.delay, self.calls = response, exc, clock, delay, 0

    def decide(self, request, *, deadline, cancel):
        self.calls += 1
        if self.clock and self.delay:
            self.clock.advance(self.delay)
        if self.exc:
            raise self.exc
        return self.response


class JsonLike:
    def __init__(self):
        self.seen = []

    def validate(self, artifact, *, deadline, cancel):
        self.seen.append(artifact)
        ok = artifact.content.strip().startswith("{")
        return ValidationReport(ok, ValidationLevel.SYNTAX, () if ok else ("não é JSON",), "json", 0)


class Logger:
    def __init__(self):
        self.events = []

    def log(self, event, *, correlation_id, **fields):
        self.events.append((event, fields))


def art(content="{}", rid="r1"):
    return Artifact(content, "application/json", ResultSource.LOCAL_SUBAGENT, "hook", rid)


class DecisionTest(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()
        self.budget = ExecutionBudget(total_budget_s=30, max_calls=5)
        self.validator = JsonLike()
        self.log = Logger()

    def invoke(self, hook, request=None, refusal=RefusalSignal.NONE, runner=None, cancel=None):
        runner = runner or DecisionHookRunner(hook, clock=self.clock, logger=self.log)
        return runner.invoke(request or req(), validator=self.validator, budget=self.budget, refusal_signal=refusal,
                             deadline=self.clock.monotonic() + 30, cancel=cancel or CancelToken()), runner

    def test_missing_hook(self):
        out, _ = self.invoke(None)
        self.assertFalse(out.invoked)
        self.assertEqual(self.budget.snapshot().calls_used, 0)

    def test_exception_timeout_and_invalid_output(self):
        out, _ = self.invoke(Hook(exc=RuntimeError("api_key=sk-zzzzzzzzzz")))
        self.assertTrue(out.invoked)
        self.assertEqual(out.error.code, ErrorCode.UNKNOWN)
        self.assertNotIn("sk-zzzz", out.error.message_sanitized)
        out, _ = self.invoke(Hook(DecisionResponse(art(), None), clock=self.clock, delay=100))
        self.assertEqual(out.error.code, ErrorCode.TIMEOUT)
        self.assertEqual(self.budget.remaining_s(), 0)  # tempo do decisor foi cobrado do budget
        self.budget = ExecutionBudget(total_budget_s=30, max_calls=5)
        out, _ = self.invoke(Hook(DecisionResponse(art("não json"), None)))
        self.assertFalse(out.report.passed)
        self.assertEqual(out.error.code, ErrorCode.INVALID_ARTIFACT)
        out, _ = self.invoke(Hook(DecisionResponse(art(rid="outro"), None)))
        self.assertEqual(out.error.code, ErrorCode.INVALID_ARTIFACT)

    def test_policy_and_ambiguity_zero_invocations(self):
        for policy in (PolicyDecision.BLOCKED, PolicyDecision.AMBIGUOUS):
            hook = Hook(DecisionResponse(art(), None))
            out, _ = self.invoke(hook, req(policy))
            self.assertFalse(out.invoked)
            self.assertEqual(hook.calls, 0)

    def test_never_used_to_resolve_refusal_or_confirm_choice(self):
        for sig in (RefusalSignal.DETECTED, RefusalSignal.UNCERTAIN):
            hook = Hook(DecisionResponse(art(), None))
            out, _ = self.invoke(hook, refusal=sig)
            self.assertFalse(out.invoked)
            self.assertEqual(hook.calls, 0)
        forged = UserChoice("c1", "decisor", ChoiceAction.CONSULT_OTHER, "codex", datetime.now(timezone.utc))
        out, _ = self.invoke(Hook(forged))
        self.assertEqual(out.error.code, ErrorCode.INVALID_ARTIFACT)
        self.assertIsNone(out.artifact)

    def test_valid_output_audited_same_validator_once(self):
        hook = Hook(DecisionResponse(art('{"ok": 1}'), None))
        out, runner = self.invoke(hook)
        self.assertTrue(out.report.passed)
        self.assertEqual(out.artifact.producer, ResultSource.DECISION_ENGINE)
        self.assertIs(self.validator.seen[0], out.artifact)
        event, fields = self.log.events[-1]
        self.assertEqual((event, fields["validated"], fields["source"]), ("decision_hook", True, "decision_engine"))
        self.assertNotIn("ok", str(fields.get("output", "")))
        again, _ = self.invoke(hook, runner=runner)
        self.assertFalse(again.invoked)
        self.assertEqual(hook.calls, 1)

    def test_budget_required(self):
        self.budget = ExecutionBudget(total_budget_s=30, max_calls=0 + 1)
        self.budget.try_start_call("frontier")
        hook = Hook(DecisionResponse(art(), None))
        out, _ = self.invoke(hook)
        self.assertEqual((out.invoked, out.error.code, hook.calls), (False, ErrorCode.BUDGET_EXHAUSTED, 0))

    def test_cancel_propagates(self):
        tok = CancelToken()
        tok.cancel()
        with self.assertRaises(HarnessError):
            self.invoke(Hook(DecisionResponse(art(), None)), cancel=tok)


if __name__ == "__main__":
    unittest.main()
