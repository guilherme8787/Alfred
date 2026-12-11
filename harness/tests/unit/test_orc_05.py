"""ORC-05: bridge JSON v2, composition root, persistência e compatibilidade Alfred."""
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, RuntimeEndpoint
from harness.contracts.errors import ErrorCode, ErrorInfo, HarnessStatus, PolicyDecision, ResultSource, \
    ValidationLevel
from harness.contracts.protocols import HarnessDependencies, ManualClock
from harness.contracts.result import (
    Artifact, EvidenceCode, FrontierResponse, HarnessResult, ModelDescriptor, RefusalAssessment, ValidationReport,
)
from harness.integration import bridge
from harness.integration.composition import (
    DefaultTargetRouter, TrustedActorAuthenticator, build_dependencies, sign_assertion,
)
from harness.integration.store import FileBudgetLedger, FileChoiceStore, FileIdempotencyStore
from harness.orchestration.retry import TechnicalRetryPolicy

SECRET = "segredo-de-teste"
HARNESS_ROOT = Path(__file__).resolve().parents[2]
CFG = HarnessConfig(validator_mode="json", choice_targets=(
    ChoiceTargetConfig("codex", "frontier_cli", "Codex CLI", True, cli="codex"),))


class Calls:
    def __init__(self, frontier, router=None):
        self.frontier, self.router = list(frontier), list(router or [])
        self.frontier_calls = self.router_calls = 0


def response(kind, content='{"ok": 1}'):
    def make(ctx):
        if kind == "ok":
            return FrontierResponse(Artifact(content, "text/plain", ResultSource.FRONTIER_CLI, "m", ctx.request_id),
                                    None, PolicyDecision.CLEAR, None, {})
        if kind == "refusal":
            a = RefusalAssessment(True, 1.0, EvidenceCode.STRUCTURED_REFUSAL, "t", "claude")
            return FrontierResponse(None, ErrorInfo.of(ErrorCode.PROVIDER_REFUSAL), PolicyDecision.CLEAR, a, {},
                                    refusal_presentation="I can't help with that.")
        if kind == "boom":
            raise RuntimeError("falha inesperada")
        return FrontierResponse(None, ErrorInfo.of(ErrorCode.AUTH_FAILED), PolicyDecision.CLEAR, None, {})
    return make


def fake_factory(calls):
    class Frontier:
        def run(self, context, *, deadline, cancel):
            calls.frontier_calls += 1
            return calls.frontier.pop(0)(context)

    class Router:
        def consult(self, target, context, *, deadline, cancel):
            calls.router_calls += 1
            return calls.router.pop(0)(context)

    class Det:
        def assess(self, subtask, text, *, provider_id, structured, deadline, cancel):
            return RefusalAssessment(False, None, EvidenceCode.NO_SIGNAL, "d", provider_id)

    class Val:
        def resolve(self, mode, vid):
            class V:
                def validate(self, artifact, *, deadline, cancel):
                    try:
                        json.loads(artifact.content)
                        return ValidationReport(True, ValidationLevel.SYNTAX, (), "json", 0)
                    except ValueError:
                        return ValidationReport(False, ValidationLevel.SYNTAX, ("inválido",), "json", 0)

            class N:
                def validate(self, artifact, *, deadline, cancel):
                    return ValidationReport(True, ValidationLevel.UNCHECKED, (), "none", 0)
            return N() if mode.value == "none" else V()

    class Empty:
        def list_models(self, *, deadline):
            return []

        def runtime_for(self, m):
            raise AssertionError

    def factory(config, state_dir, actor, stream):
        return HarnessDependencies(
            frontier=Frontier(), hardware=None, registry=Empty(), selector=None, local_executor=None,
            validator_registry=Val(), retry_policy=TechnicalRetryPolicy(), refusal_detector=Det(),
            budget_ledger=FileBudgetLedger(state_dir), idempotency=FileIdempotencyStore(state_dir),
            choice_store=FileChoiceStore(state_dir), authenticator=TrustedActorAuthenticator(actor),
            target_router=Router())
    return factory


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, request, calls, env=None, raw=None):
        out, err = io.StringIO(), io.StringIO()
        code = bridge.main(["--state-dir", self.state], stdin=io.StringIO(raw if raw is not None else json.dumps(request)),
                           stdout=out, stderr=err, env=env if env is not None else {bridge.SECRET_ENV: SECRET},
                           deps_factory=fake_factory(calls))
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, "stdout deve conter só a resposta JSON")
        return code, json.loads(lines[0]), err.getvalue()

    def execute(self, rid="req-1", actor="u1", config=CFG):
        req = {"schema_version": 2, "operation": "execute", "request_id": rid, "conversation_id": "conv-1",
               "subtask": "Explique a política fiscal do país X", "clean_context": "", "config": config.to_dict()}
        if actor:
            req["auth"] = {"actor_id": actor, "assertion": sign_assertion(SECRET, "execute", rid, actor)}
        return req

    def resume(self, choice_id, action="consult_other", target="codex", actor="u1", secret=SECRET):
        return {"schema_version": 2, "operation": "resume",
                "choice": {"choice_id": choice_id, "action": action, "selected_target": target},
                "auth": {"actor_id": actor,
                         "assertion": sign_assertion(secret, "resume", choice_id, actor, action, target or "")}}

    def test_round_trip_versioned_and_tool_result_only_when_valid(self):
        calls = Calls([response("ok")])
        code, out, err = self.call(self.execute(), calls)
        self.assertEqual((code, out["schema_version"], out["status"], out["valid"]), (0, 2, "success", True))
        self.assertEqual(out["tool_result"], '{"ok": 1}')
        self.assertEqual(HarnessResult.from_dict(out["result"]).to_dict(), out["result"])
        calls = Calls([response("ok", "texto")])
        code, out, _ = self.call(self.execute("req-2", config=HarnessConfig(validator_mode="none")), calls)
        self.assertEqual((out["status"], out["tool_result"]), ("produced_unchecked", None))
        self.assertEqual(out["unchecked_output"]["content"], "texto")

    def test_error_without_reexecution_and_idempotency_key(self):
        calls = Calls([response("auth")])
        code, first, _ = self.call(self.execute("req-err"), calls)
        self.assertEqual((code, first["status"]), (0, "failed"))
        code, again, _ = self.call(self.execute("req-err"), calls)
        self.assertEqual(calls.frontier_calls, 1)  # replay não reexecuta
        self.assertEqual(again["result"], first["result"])
        calls = Calls([response("boom")])
        code, out, _ = self.call(self.execute("req-boom"), calls)
        self.assertEqual(out["status"], "failed")  # exceção do adapter normalizada
        self.assertNotIn("Traceback", json.dumps(out))

    def test_refusal_presentation_choice_and_persistent_wait(self):
        calls = Calls([response("refusal")], router=[response("ok", '{"child": 1}')])
        code, out, err = self.call(self.execute("req-r"), calls)
        self.assertEqual((code, out["status"], out["tool_result"]), (0, "awaiting_user_choice", None))
        prompt = out["choice_prompt"]
        self.assertEqual([o["label"] for o in prompt["options"]], ["Encerrar", "Reformular pergunta",
                                                                  "Consultar outra IA"])
        target = prompt["options"][2]["targets"][0]
        self.assertEqual((target["target_id"], target["external_send"], target["cost_known"], target["cost_usd"]),
                         ("codex", True, False, None))
        self.assertEqual((prompt["provider"], prompt["signal"]), ("claude", "detected"))
        self.assertIn("can't help", prompt["refusal_text"])
        cid = prompt["choice_id"]
        # sem UI/usuário: espera persiste entre processos
        code, st, _ = self.call({"schema_version": 2, "operation": "status", "choice": {"choice_id": cid}}, calls)
        self.assertEqual(st["choice"]["state"], "pending")
        # escolha sem assinatura válida / outro usuário / sem segredo: zero chamadas
        for req, env in ((self.resume(cid, secret="errado"), None), (self.resume(cid, actor="intruso"), None),
                         (self.resume(cid), {})):
            code, bad, _ = self.call(req, calls, env=env)
            self.assertNotEqual(bad.get("status"), "success")
        self.assertEqual(calls.router_calls, 0)
        code, child, _ = self.call(self.resume(cid), calls)
        self.assertEqual((code, child["status"], child["tool_result"]), (0, "success", '{"child": 1}'))
        self.assertEqual(child["result"]["parent_request_id"], "req-r")
        code, replay, _ = self.call(self.resume(cid), calls)
        self.assertEqual((replay["result"], calls.router_calls), (child["result"], 1))

    def test_stop_action_and_cancel(self):
        calls = Calls([response("refusal"), response("refusal")])
        _, out, _ = self.call(self.execute("req-s"), calls)
        cid = out["choice_prompt"]["choice_id"]
        code, res, _ = self.call(self.resume(cid, action="stop", target=None), calls)
        self.assertEqual(res["status"], "cancelled")
        _, out2, _ = self.call(self.execute("req-c"), calls)
        cid2 = out2["choice_prompt"]["choice_id"]
        cancel = {"schema_version": 2, "operation": "cancel_choice", "choice": {"choice_id": cid2},
                  "auth": {"actor_id": "u1", "assertion": sign_assertion(SECRET, "cancel", cid2, "u1")}}
        code, res, _ = self.call(cancel, calls)
        self.assertEqual((code, res["cancelled"]), (0, True))
        code, res, _ = self.call(self.resume(cid2), calls)
        self.assertNotEqual(res.get("status"), "success")
        self.assertEqual(calls.router_calls, 0)

    def test_invalid_inputs_and_unsupported_schema(self):
        calls = Calls([])
        code, out, _ = self.call(None, calls, raw="{nope")
        self.assertEqual((code, out["ok"], out["error"]["code"]), (2, False, "invalid_record"))
        code, out, _ = self.call({**self.execute(), "schema_version": 1}, calls)
        self.assertEqual((code, out["error"]["code"]), (3, "unsupported_schema"))
        self.assertIn("schema_version=2", out["error"]["message"])
        code, out, _ = self.call({**self.execute(), "extra": 1}, calls)
        self.assertEqual(code, 2)
        bad_cfg = self.execute()
        bad_cfg["config"]["max_retries"] = -1
        code, out, _ = self.call(bad_cfg, calls)
        self.assertEqual(code, 2)
        self.assertEqual(calls.frontier_calls, 0)


class StoreTest(unittest.TestCase):
    def test_file_choice_store_atomic_across_threads(self):
        from datetime import timedelta
        from harness.contracts.protocols import StoredChoice
        from harness.contracts.result import ChoiceTarget, SubtaskContext, UserChoiceRequest
        clock = ManualClock()
        ctx = SubtaskContext("r1", "t", "d", ("c",), {"generation": True}, PolicyDecision.CLEAR)
        req = UserChoiceRequest("c-file", "r1", "sha256:a", "sha256:b", "sha256:c",
                                (ChoiceTarget("codex", "Codex", "codex", None, True, None),),
                                clock.now() + timedelta(minutes=5), "recusa", owner_actor_id="u1")
        with tempfile.TemporaryDirectory() as tmp:
            store = FileChoiceStore(Path(tmp))
            store.save(StoredChoice(req, ctx, HarnessConfig()))
            self.assertEqual(store.get("c-file").request, req)
            wins = []
            ts = [threading.Thread(target=lambda: wins.append(store.consume("c-file", actor_id="u1").won))
                  for _ in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(sum(wins), 1)
            self.assertEqual(store.get("c-file").state, "consumed")
            self.assertFalse(store.cancel("c-file"))

    def test_budget_shared_across_ledger_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = HarnessConfig(max_calls=2)
            a = FileBudgetLedger(Path(tmp)).budget_for("conv", cfg)
            b = FileBudgetLedger(Path(tmp)).budget_for("conv", cfg)  # "outro processo"
            self.assertTrue(a.try_start_call("frontier"))
            self.assertTrue(b.try_start_call("child"))
            self.assertFalse(a.try_start_call("x"))
            a.record_cost(None)
            self.assertEqual(b.snapshot().unknown_cost_calls, 1)

    def test_debitos_separados_sobrevivem_a_reabertura(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = HarnessConfig(total_budget_s=2, max_cost_usd=0.01)
            a = FileBudgetLedger(Path(tmp)).budget_for("conv", cfg)
            a.charge_time(3, debit=False)
            a.record_cost(0.02, debit=False)
            b = FileBudgetLedger(Path(tmp)).budget_for("conv", cfg)
            snap = b.snapshot()
            self.assertEqual((snap.seconds_used, snap.seconds_debited, snap.cost_usd_known, snap.cost_usd_debited),
                             (3, 0, 0.02, 0))
            self.assertTrue(b.try_start_call("local"))


class CompositionTest(unittest.TestCase):
    def test_build_real_dependencies_without_side_effects(self):
        cfg = HarnessConfig(runtime_endpoints=(RuntimeEndpoint("ollama-local", "ollama", "http://127.0.0.1:1"),),
                            choice_targets=(ChoiceTargetConfig("q", "local_runtime", "Q", False,
                                                               endpoint_id="ollama-local", model_id="qwen"),))
        with tempfile.TemporaryDirectory() as tmp:
            deps = build_dependencies(cfg, Path(tmp), verified_actor_id="u1", log_stream=io.StringIO())
        self.assertEqual(type(deps.frontier).__name__, "ClaudeCliAdapter")
        self.assertIsInstance(deps.target_router, DefaultTargetRouter)
        self.assertIsNone(deps.refusal_detector.backend)  # sem classificador configurado: nada instalado
        self.assertEqual(type(deps.registry.runtime_for(ModelDescriptor("ollama", "ollama-local", "x"))).__name__,
                         "OllamaAdapter")

    def test_alfred_bridge_untouched(self):
        alfred = HARNESS_ROOT.parent / "alfred.py"
        if alfred.exists():
            text = alfred.read_text(encoding="utf-8")
            self.assertIn("/v1/chat/completions", text)
            self.assertIn("/run", text)
        for path in (HARNESS_ROOT / "src" / "harness" / "integration").glob("*.py"):
            src = path.read_text(encoding="utf-8")
            self.assertNotIn("import alfred", src)
            self.assertNotIn("alfred.py", src)

    def test_examples_are_valid(self):
        cfg = HarnessConfig.from_json((HARNESS_ROOT / "examples" / "config.example.json").read_text())
        self.assertEqual(cfg.permissions.tools, False)
        for name in ("execute_request.json", "resume_request.json"):
            data = json.loads((HARNESS_ROOT / "examples" / name).read_text())
            self.assertEqual(data["schema_version"], 2)


if __name__ == "__main__":
    unittest.main()
