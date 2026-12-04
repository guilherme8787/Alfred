"""EXC-03: executor local com runtime fake."""
import unittest

from harness.contracts.errors import ErrorCode, HarnessError, PolicyDecision, ResultSource
from harness.contracts.protocols import CancelToken, LocalExecutor, ManualClock
from harness.contracts.result import Artifact, ModelDescriptor, SubtaskContext
from harness.execution.local import LocalSubagentExecutor

MODEL = ModelDescriptor("fake", "local", "m1")


class FakeRuntime:
    def __init__(self, content="{\"ok\": true}", exc=None, request_id=None, on_call=None):
        self.content, self.exc, self.rid, self.on_call = content, exc, request_id, on_call
        self.calls = []
        self.list_calls = 0

    def list_models(self, *, deadline):
        self.list_calls += 1
        return [MODEL]

    def generate(self, model, context, *, deadline, cancel):
        self.calls.append(context)
        if self.on_call:
            self.on_call()
        if self.exc:
            raise self.exc
        return Artifact(self.content, "text/plain", ResultSource.LOCAL_SUBAGENT, model.model_id,
                        self.rid or context.request_id)


def ctx(policy=PolicyDecision.CLEAR, gen=True, data="dados sk-canary000111222333"):
    return SubtaskContext("r1", "gere", data, ("c1",), {"generation": gen, "tools": False}, policy)


class LocalExecutorTest(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()
        self.ex = LocalSubagentExecutor(clock=self.clock)

    def run_(self, rt, c=None, cancel=None, deadline=None):
        return self.ex.execute(rt, MODEL, c or ctx(), deadline=deadline or self.clock.monotonic() + 30,
                               cancel=cancel or CancelToken())

    def code(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info.code

    def test_single_call_and_minimized_payload(self):
        rt = FakeRuntime()
        self.assertIsInstance(self.ex, LocalExecutor)
        art = self.run_(rt)
        self.assertEqual(len(rt.calls), 1)
        self.assertEqual(rt.list_calls, 0)  # sem discovery interno
        self.assertEqual((art.content, art.producer, art.model), ('{"ok": true}', ResultSource.LOCAL_SUBAGENT, "m1"))
        self.assertNotIn("sk-canary", rt.calls[0].data)
        self.assertEqual(rt.calls[0].constraints, ("c1",))

    def test_policy_and_ambiguous_zero_calls(self):
        for c, code in ((ctx(PolicyDecision.BLOCKED), ErrorCode.POLICY_BLOCKED),
                        (ctx(PolicyDecision.AMBIGUOUS), ErrorCode.POLICY_AMBIGUOUS),
                        (ctx(gen=False), ErrorCode.POLICY_BLOCKED)):
            rt = FakeRuntime()
            self.assertEqual(self.code(lambda: self.run_(rt, c)), code)
            self.assertEqual(rt.calls, [])

    def test_empty_artifact_reported(self):
        self.assertEqual(self.code(lambda: self.run_(FakeRuntime(content="  "))), ErrorCode.INVALID_ARTIFACT)
        self.assertEqual(self.code(lambda: self.run_(FakeRuntime(request_id="outro"))), ErrorCode.INVALID_ARTIFACT)

    def test_exceptions_normalized_without_retry(self):
        cases = [(TimeoutError(), ErrorCode.TIMEOUT), (ConnectionRefusedError(), ErrorCode.UNAVAILABLE),
                 (ValueError("token=sk-secret123456789"), ErrorCode.UNKNOWN),
                 (HarnessError.of(ErrorCode.RESOURCE_EXHAUSTED, "oom"), ErrorCode.RESOURCE_EXHAUSTED)]
        for exc, code in cases:
            rt = FakeRuntime(exc=exc)
            with self.assertRaises(HarnessError) as cm:
                self.run_(rt)
            self.assertEqual(cm.exception.info.code, code)
            self.assertEqual(len(rt.calls), 1)  # sem retry interno
            self.assertNotIn("sk-secret", cm.exception.info.message_sanitized)

    def test_cancellation_and_deadline(self):
        tok = CancelToken()
        tok.cancel()
        rt = FakeRuntime()
        self.assertEqual(self.code(lambda: self.run_(rt, cancel=tok)), ErrorCode.CANCELLED)
        self.assertEqual(rt.calls, [])
        tok2 = CancelToken()
        rt2 = FakeRuntime(on_call=tok2.cancel, exc=HarnessError.of(ErrorCode.UNAVAILABLE))
        self.assertEqual(self.code(lambda: self.run_(rt2, cancel=tok2)), ErrorCode.CANCELLED)
        rt3 = FakeRuntime()
        self.assertEqual(self.code(lambda: self.run_(rt3, deadline=self.clock.monotonic() - 1)), ErrorCode.TIMEOUT)
        self.assertEqual(rt3.calls, [])

    def test_generated_code_not_executed(self):
        art = self.run_(FakeRuntime(content="import os\nos.system('rm -rf /tmp/x')"))
        self.assertIn("os.system", art.content)


if __name__ == "__main__":
    unittest.main()
