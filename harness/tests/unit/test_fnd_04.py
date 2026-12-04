"""FND-04: Protocols, fakes sem backend, CancelToken, relógio e transporte HTTP."""
import http.server
import json
import pickle
import threading
import unittest
from datetime import timedelta

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig
from harness.contracts.errors import (
    ChoiceAction, ErrorCode, HarnessError, HarnessStatus, PolicyDecision, ResultSource, Tier,
    ValidationLevel, ValidatorMode,
)
from harness.contracts.protocols import (
    CancelToken, ChoiceAuthenticator, ChoiceStore, ClassifierBackend, ConsumeOutcome, DecisionEngine,
    FrontierAdapter, HardwareProvider, HarnessDependencies, LocalExecutor, ManualClock, ModelRegistry,
    ModelSelector, NullLogger, NullMetrics, RefusalDetector, RetryDecision, RetryPolicy, RuntimeAdapter,
    StoredChoice, SystemClock, TargetRouter, UrllibHttpTransport, Validator, ValidatorRegistry,
    ensure_time_left,
)
from harness.contracts.result import (
    Artifact, ChoiceTarget, DecisionResponse, EvidenceCode, FrontierResponse, HardwareInventory,
    HarnessResult, ModelDescriptor, RefusalAssessment, Selection, SubtaskContext, UserChoice,
    UserChoiceRequest, ValidationReport,
)

CLOCK = ManualClock()


def make_ctx(rid="r1"):
    return SubtaskContext(rid, "tarefa", "dados", ("c1",), {"generation": True, "tools": False},
                          PolicyDecision.CLEAR)


class FakeFrontier:
    def __init__(self):
        self.calls = 0

    def run(self, context, *, deadline, cancel):
        self.calls += 1
        return FrontierResponse(Artifact("{}", "application/json", ResultSource.FRONTIER_CLI, "fake",
                                         context.request_id), None, PolicyDecision.CLEAR, None, {})


class FakeHardware:
    def inventory(self, *, refresh, deadline):
        return HardwareInventory((), 4, 2048, None, CLOCK.now())


MODEL = ModelDescriptor("fake", "local", "m1", ("json",), 4096, None, 1000)


class FakeRuntime:
    def list_models(self, *, deadline):
        return [MODEL]

    def generate(self, model, context, *, deadline, cancel):
        return Artifact("[]", "application/json", ResultSource.LOCAL_SUBAGENT, model.model_id, context.request_id)


class FakeRegistry:
    def __init__(self):
        self.rt = FakeRuntime()

    def list_models(self, *, deadline):
        return self.rt.list_models(deadline=deadline)

    def runtime_for(self, model):
        return self.rt


class FakeSelector:
    def __init__(self):
        self.released = []

    def reserve(self, models, inventory, config):
        return Selection(models[0], None, Tier.TIER_1_8GB, "res", CLOCK.now() + timedelta(minutes=1))

    def release(self, reservation_id):
        self.released.append(reservation_id)


class FakeExecutor:
    def execute(self, runtime, model, context, *, deadline, cancel):
        return runtime.generate(model, context, deadline=deadline, cancel=cancel)


class FakeValidator:
    def validate(self, artifact, *, deadline, cancel):
        return ValidationReport(True, ValidationLevel.SYNTAX, (), "fake", 0)


class FakeValidators:
    def resolve(self, mode, validator_id):
        return FakeValidator()


class FakeRetry:
    def decide(self, error, *, local_attempts, max_retries, remaining_s, material_change):
        return RetryDecision(False, 0.0, "fake")


class FakeDetector:
    def assess(self, subtask, response_text, *, provider_id, structured, deadline, cancel):
        return RefusalAssessment(False, 1.0, EvidenceCode.NO_SIGNAL, "fake", provider_id)


class FakeDecision:
    def decide(self, request, *, deadline, cancel):
        return DecisionResponse(None, None) if False else DecisionResponse(
            Artifact("1", "application/json", ResultSource.DECISION_ENGINE, None, request.context.request_id), None)


class FakeBackend:
    def complete(self, prompt, *, model_id, max_tokens, deadline, cancel):
        return json.dumps({"refusal": False, "confidence": 0.9, "evidence_code": "semantic_no_refusal",
                           "detector_version": "x"})


class FakeStore:
    def __init__(self):
        self._lock = threading.Lock()
        self.items = {}

    def save(self, stored):
        self.items[stored.request.choice_id] = stored

    def get(self, choice_id):
        return self.items.get(choice_id)

    def consume(self, choice_id, *, actor_id):
        import dataclasses
        with self._lock:
            s = self.items.get(choice_id)
            if s is None or s.state != "pending":
                return ConsumeOutcome(False, s)
            s = dataclasses.replace(s, state="consumed", decided_by=actor_id)
            self.items[choice_id] = s
            return ConsumeOutcome(True, s)

    def complete(self, choice_id, child_result):
        import dataclasses
        self.items[choice_id] = dataclasses.replace(self.items[choice_id], child_result=child_result)

    def cancel(self, choice_id):
        return False


class FakeAuth:
    def authorize(self, choice, request):
        return choice.actor_id == request.owner_actor_id


class FakeRouter:
    def __init__(self):
        self.calls = 0

    def consult(self, target, context, *, deadline, cancel):
        self.calls += 1
        return FakeFrontier().run(context, deadline=deadline, cancel=cancel)


def make_deps(**kw):
    base = dict(frontier=FakeFrontier(), hardware=FakeHardware(), registry=FakeRegistry(), selector=FakeSelector(),
                local_executor=FakeExecutor(), validator_registry=FakeValidators(), retry_policy=FakeRetry(),
                refusal_detector=FakeDetector(), clock=CLOCK)
    base.update(kw)
    return HarnessDependencies(**base)


class ProtocolTest(unittest.TestCase):
    def test_fakes_satisfy_interfaces(self):
        pairs = [(FakeFrontier(), FrontierAdapter), (FakeHardware(), HardwareProvider), (FakeRuntime(), RuntimeAdapter),
                 (FakeRegistry(), ModelRegistry), (FakeSelector(), ModelSelector), (FakeExecutor(), LocalExecutor),
                 (FakeValidator(), Validator), (FakeValidators(), ValidatorRegistry), (FakeRetry(), RetryPolicy),
                 (FakeDetector(), RefusalDetector), (FakeDecision(), DecisionEngine), (FakeBackend(), ClassifierBackend),
                 (FakeStore(), ChoiceStore), (FakeAuth(), ChoiceAuthenticator), (FakeRouter(), TargetRouter)]
        for obj, proto in pairs:
            self.assertIsInstance(obj, proto, proto.__name__)
        self.assertNotIsInstance(object(), FrontierAdapter)

    def test_full_call_without_runtime(self):
        deps = make_deps()
        ctx = make_ctx()
        deadline = CLOCK.monotonic() + 10
        cancel = CancelToken()
        resp = deps.frontier.run(ctx, deadline=deadline, cancel=cancel)
        self.assertIsNone(resp.error)
        models = deps.registry.list_models(deadline=deadline)
        inv = deps.hardware.inventory(refresh=True, deadline=deadline)
        sel = deps.selector.reserve(models, inv, HarnessConfig())
        try:
            art = deps.local_executor.execute(deps.registry.runtime_for(sel.model), sel.model, ctx,
                                              deadline=deadline, cancel=cancel)
            rep = deps.validator_registry.resolve(ValidatorMode.JSON, None).validate(art, deadline=deadline,
                                                                                    cancel=cancel)
        finally:
            deps.selector.release(sel.reservation_id)
        self.assertTrue(rep.validates)
        self.assertEqual(deps.selector.released, ["res"])
        a = deps.refusal_detector.assess("t", art.content, provider_id="fake", structured=None,
                                         deadline=deadline, cancel=cancel)
        self.assertFalse(a.refusal)
        self.assertIsInstance(deps.logger, NullLogger)
        self.assertIsInstance(deps.metrics, NullMetrics)

    def test_callbacks_never_in_serialized_config(self):
        deps = make_deps()
        with self.assertRaises(TypeError):
            deps.to_dict()
        with self.assertRaises(TypeError):
            pickle.dumps(deps)
        text = HarnessConfig().to_json()
        for name in ("frontier", "selector", "logger", "decision_engine_hook", "authenticator"):
            self.assertNotIn(name, json.loads(text))

    def test_resume_with_choice_shape_with_injected_store_and_auth(self):
        store, auth, router = FakeStore(), FakeAuth(), FakeRouter()
        ctx = make_ctx()
        req = UserChoiceRequest("c1", "r1", "sha256:a", "sha256:b", "sha256:c",
                                (ChoiceTarget("codex", "Codex", "codex", None, True, None),),
                                CLOCK.now() + timedelta(minutes=5), "recusa", owner_actor_id="u1")
        cfg = HarnessConfig(choice_targets=(ChoiceTargetConfig("codex", "frontier_cli", "Codex", True, cli="codex"),))
        store.save(StoredChoice(req, ctx, cfg))

        def resume(choice, deps):  # implementação mínima conforme o Protocol
            stored = deps.choice_store.get(choice.choice_id)
            if not deps.authenticator.authorize(choice, stored.request):
                return HarnessResult(stored.request.parent_request_id, HarnessStatus.FAILED, ResultSource.NONE)
            outcome = deps.choice_store.consume(choice.choice_id, actor_id=choice.actor_id)
            if not outcome.won:
                return outcome.stored.child_result
            resp = deps.target_router.consult(stored.config.target(choice.selected_target), stored.context,
                                              deadline=CLOCK.monotonic() + 5, cancel=CancelToken())
            res = HarnessResult("child", HarnessStatus.PRODUCED_UNCHECKED, ResultSource.FRONTIER_CLI,
                                output=resp.artifact.content, attempts=1, frontier_attempts=1,
                                parent_request_id="r1", choice_id=choice.choice_id)
            deps.choice_store.complete(choice.choice_id, res)
            return res

        deps = make_deps(choice_store=store, authenticator=auth, target_router=router)
        intruder = UserChoice("c1", "u2", ChoiceAction.CONSULT_OTHER, "codex", CLOCK.now())
        self.assertEqual(resume(intruder, deps).status, HarnessStatus.FAILED)
        self.assertEqual(router.calls, 0)
        ok = UserChoice("c1", "u1", ChoiceAction.CONSULT_OTHER, "codex", CLOCK.now())
        first = resume(ok, deps)
        again = resume(ok, deps)
        self.assertEqual(first, again)
        self.assertEqual(router.calls, 1)


class PrimitivesTest(unittest.TestCase):
    def test_cancel_token_callbacks_and_precedence(self):
        tok = CancelToken()
        hits = []
        remove = tok.on_cancel(lambda: hits.append("a"))
        tok.on_cancel(lambda: hits.append("b"))
        remove()
        tok.cancel("usuario")
        tok.cancel("de novo")
        self.assertEqual(hits, ["b"])
        self.assertEqual(tok.reason, "usuario")
        tok.on_cancel(lambda: hits.append("late"))
        self.assertEqual(hits, ["b", "late"])
        clock = ManualClock()
        with self.assertRaises(HarnessError) as cm:
            ensure_time_left(clock.monotonic() - 1, clock, tok)
        self.assertEqual(cm.exception.info.code, ErrorCode.CANCELLED)
        with self.assertRaises(HarnessError) as cm:
            ensure_time_left(clock.monotonic() - 1, clock, CancelToken())
        self.assertEqual(cm.exception.info.code, ErrorCode.TIMEOUT)

    def test_manual_clock(self):
        c = ManualClock()
        t0, w0 = c.monotonic(), c.now()
        self.assertTrue(c.sleep(5))
        self.assertEqual(c.monotonic() - t0, 5)
        self.assertEqual((c.now() - w0).total_seconds(), 5)
        tok = CancelToken()
        tok.cancel()
        self.assertFalse(c.sleep(5, tok))
        self.assertFalse(SystemClock().sleep(5, tok))
        self.assertIsNotNone(SystemClock().now().tzinfo)

    def test_stored_choice_state(self):
        with self.assertRaises(ValueError):
            StoredChoice(None, None, None, state="approved")


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/")
            self.end_headers()
            return
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"nope")
            return
        body = b"linha1\nlinha2\nlinha3\n" if self.path == "/lines" else b"x" * 5000
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def req(self, path, **kw):
        args = dict(headers={}, body=None, timeout_s=5, cancel=CancelToken(), max_bytes=100000)
        args.update(kw)
        return UrllibHttpTransport().request("GET", self.base + path, **args)

    def test_status_truncation_lines_and_no_redirect(self):
        self.assertEqual(self.req("/missing").status, 404)
        r = self.req("/big", max_bytes=100)
        self.assertTrue(r.truncated)
        self.assertEqual(len(r.body), 100)
        seen = []
        r = self.req("/lines", on_line=lambda line: seen.append(line) or len(seen) < 2)
        self.assertTrue(r.aborted)
        self.assertEqual(seen, [b"linha1\n", b"linha2\n"])
        self.assertEqual(self.req("/redirect").status, 302)  # não segue para outro host

    def test_unavailable_and_cancelled(self):
        with self.assertRaises(HarnessError) as cm:
            UrllibHttpTransport().request("GET", "http://127.0.0.1:1/", headers={}, body=None, timeout_s=2,
                                          cancel=CancelToken(), max_bytes=10)
        self.assertEqual(cm.exception.info.code, ErrorCode.UNAVAILABLE)
        tok = CancelToken()
        tok.cancel()
        with self.assertRaises(HarnessError) as cm:
            self.req("/big", cancel=tok)
        self.assertEqual(cm.exception.info.code, ErrorCode.CANCELLED)
        with self.assertRaises(HarnessError) as cm:
            self.req("/big", timeout_s=0)
        self.assertEqual(cm.exception.info.code, ErrorCode.TIMEOUT)


if __name__ == "__main__":
    unittest.main()
