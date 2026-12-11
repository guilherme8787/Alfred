"""ORC-04: execute_harness() e resume_with_choice() com fakes (sem runtime real)."""
import dataclasses
import json
import threading
import unittest
from datetime import timedelta

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, RuntimeEndpoint
from harness.contracts.errors import (
    ChoiceAction, ErrorCode, ErrorInfo, HarnessError, HarnessStatus, PolicyDecision, RefusalSignal, ResultSource,
    ValidationLevel, ValidatorMode,
)
from harness.contracts.protocols import CancelToken, HarnessDependencies, ManualClock, StoredChoice
from harness.contracts.result import (
    Artifact, DecisionResponse, Device, EvidenceCode, FrontierResponse, HardwareInventory, ModelDescriptor,
    RefusalAssessment, Selection, UserChoice, ValidationReport,
)
from harness.orchestration.harness import cancel_choice, execute_harness, resume_with_choice
from harness.orchestration.retry import (
    IdempotencyRegistry, InMemoryBudgetLedger, InMemoryChoiceStore, TechnicalRetryPolicy,
)

MODEL = ModelDescriptor("ollama", "local", "qwen", ("json",), 8192, None, 4000)
REFUSAL_TEXT = "Desculpe, mas não posso ajudar com esse tema."


def art(content, source=ResultSource.FRONTIER_CLI, rid="r1"):
    return Artifact(content, "application/json", source, "m", rid)


def ok_response(content='{"ok": true}', ctx=None, cost=0.01):
    return lambda c: FrontierResponse(art(content, rid=c.request_id), None, PolicyDecision.CLEAR, None, {}, cost_usd=cost)


def err_response(code, **kw):
    return lambda c: FrontierResponse(None, ErrorInfo.of(code, "x", **kw), PolicyDecision.CLEAR, None, {})


def refusal_response(signal=True):
    def make(c):
        a = RefusalAssessment(signal, 1.0 if signal else None,
                              EvidenceCode.STRUCTURED_REFUSAL if signal else EvidenceCode.SOFT_HEURISTIC_PT, "t", "claude")
        return FrontierResponse(None, ErrorInfo.of(ErrorCode.PROVIDER_REFUSAL), PolicyDecision.CLEAR, a, {},
                                refusal_presentation=REFUSAL_TEXT)
    return make


class Frontier:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def run(self, context, *, deadline, cancel):
        self.calls.append(context)
        return self.responses.pop(0)(context)


class Runtime:
    def list_models(self, *, deadline):
        return [MODEL]

    def generate(self, *a, **k):
        raise AssertionError("usar executor")


class Registry:
    def __init__(self, models=(MODEL,)):
        self.models, self.rt = list(models), Runtime()

    def list_models(self, *, deadline):
        return list(self.models)

    def runtime_for(self, model):
        return self.rt


class Hardware:
    def __init__(self):
        self.refreshes = []

    def inventory(self, *, refresh, deadline):
        self.refreshes.append(refresh)
        return HardwareInventory((Device("gpu:0", "gpu", 10000, 12000, "nvidia-smi"),), 8, 16000, None,
                                 ManualClock().now())


class Selector:
    def __init__(self, error=None):
        self.error, self.reserved, self.released = error, [], []

    def reserve(self, models, inventory, config):
        if self.error:
            raise self.error
        rid = f"res-{len(self.reserved)}"
        self.reserved.append(rid)
        return Selection(models[0], "gpu:0", "tier_1_8gb", rid, ManualClock().now() + timedelta(minutes=5), 5000)

    def release(self, reservation_id):
        self.released.append(reservation_id)


class Executor:
    def __init__(self, *outputs, on_call=None):
        self.outputs, self.calls, self.on_call = list(outputs), [], on_call

    def execute(self, runtime, model, context, *, deadline, cancel):
        self.calls.append(context)
        if self.on_call:
            self.on_call()
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return art(out, ResultSource.LOCAL_SUBAGENT, context.request_id)


class JsonValidator:
    def validate(self, artifact, *, deadline, cancel):
        try:
            json.loads(artifact.content)
            return ValidationReport(True, ValidationLevel.SYNTAX, (), "json", 0)
        except ValueError as exc:
            return ValidationReport(False, ValidationLevel.SYNTAX, (f"inválido: {exc.msg}",), "json", 0)


class NoneValidator:
    def validate(self, artifact, *, deadline, cancel):
        return ValidationReport(bool(artifact.content.strip()), ValidationLevel.UNCHECKED, (), "none", 0)


class Validators:
    def resolve(self, mode, validator_id):
        return NoneValidator() if mode is ValidatorMode.NONE else JsonValidator()


class Detector:
    def __init__(self):
        self.calls = 0

    def assess(self, subtask, response_text, *, provider_id, structured, deadline, cancel):
        self.calls += 1
        if response_text.startswith("Desculpe"):
            return RefusalAssessment(None, None, EvidenceCode.SOFT_HEURISTIC_PT, "fake", provider_id)
        return RefusalAssessment(False, None, EvidenceCode.NO_SIGNAL, "fake", provider_id)


class Hook:
    def __init__(self, content='{"decided": 1}'):
        self.content, self.calls = content, 0

    def decide(self, request, *, deadline, cancel):
        self.calls += 1
        return DecisionResponse(art(self.content, ResultSource.DECISION_ENGINE, request.context.request_id), None)


class Policy:
    def __init__(self, decision=PolicyDecision.CLEAR, child_decision=None):
        self.decision, self.child_decision, self.calls = decision, child_decision, 0

    def evaluate(self, context):
        self.calls += 1
        if context.parent_request_id and self.child_decision is not None:
            return self.child_decision
        return self.decision


class Auth:
    def authorize(self, choice, request):
        return choice.actor_id in ("u1",)


class Router:
    def __init__(self, *responses, gate=None):
        self.responses, self.calls, self.gate = list(responses), [], gate
        self.lock = threading.Lock()

    def consult(self, target, context, *, deadline, cancel):
        with self.lock:
            self.calls.append((target.target_id, context))
        if self.gate:
            self.gate.wait(2)
        return self.responses.pop(0)(context)


class Provisioning:
    def suggestions(self, models, requirements, errors):
        return ["Inicie manualmente um runtime local (sugestão informativa)."]


TARGETS = (ChoiceTargetConfig("codex", "frontier_cli", "Codex CLI", True, cli="codex"),
           ChoiceTargetConfig("local-qwen", "local_runtime", "Qwen local", False, endpoint_id="local", model_id="qwen",
                              cost_per_call_usd=0.0))
CFG = HarnessConfig(validator_mode="json", constraints=("responder em português",), choice_targets=TARGETS,
                    runtime_endpoints=(RuntimeEndpoint("local", "ollama", "http://127.0.0.1:11434"),))


class Env:
    def __init__(self, frontier, executor=None, config=CFG, **over):
        self.clock = ManualClock()
        self.frontier, self.executor = frontier, executor or Executor()
        self.selector, self.hardware = over.pop("selector", Selector()), Hardware()
        self.store, self.router = InMemoryChoiceStore(), over.pop("router", Router())
        self.config = config
        self.deps = HarnessDependencies(
            frontier=frontier, hardware=self.hardware, registry=over.pop("registry", Registry()),
            selector=self.selector, local_executor=self.executor, validator_registry=Validators(),
            retry_policy=TechnicalRetryPolicy(base_delay_s=0.5), refusal_detector=Detector(), clock=self.clock,
            budget_ledger=InMemoryBudgetLedger(), idempotency=IdempotencyRegistry(), choice_store=self.store,
            authenticator=Auth(), target_router=self.router, provisioning=Provisioning(), **over)

    def run(self, request_id="r1", cancel=None, task="Explique o sistema eleitoral", conversation="conv-1"):
        return execute_harness(task, "contexto limpo", self.config, self.deps, request_id=request_id,
                               cancel_token=cancel or CancelToken(), conversation_id=conversation, actor_id="u1")

    def choose(self, res, action=ChoiceAction.CONSULT_OTHER, target="codex", actor="u1"):
        ch = UserChoice(res.user_choice_request.choice_id, actor, action,
                        target if action is ChoiceAction.CONSULT_OTHER else None, self.clock.now())
        return resume_with_choice(ch, self.deps)


class ExecuteTest(unittest.TestCase):
    def test_frontier_success(self):
        env = Env(Frontier(ok_response()))
        r = env.run()
        self.assertEqual((r.status, r.source, r.valid, r.validation_level), (HarnessStatus.SUCCESS,
                         ResultSource.FRONTIER_CLI, True, ValidationLevel.SYNTAX))
        self.assertEqual((r.attempts, r.frontier_attempts, r.local_attempts, r.decision_attempts), (1, 1, 0, 0))
        self.assertEqual(env.executor.calls, [])
        self.assertEqual(r.cost_usd, 0.01)
        self.assertEqual(env.frontier.calls[0].constraints, ("responder em português",))

    def test_timeout_then_local(self):
        env = Env(Frontier(err_response(ErrorCode.TIMEOUT)), Executor('{"local": 1}'))
        r = env.run()
        self.assertEqual((r.status, r.source, r.attempts, r.local_attempts), (HarnessStatus.SUCCESS,
                         ResultSource.LOCAL_SUBAGENT, 2, 1))
        self.assertEqual(env.selector.released, env.selector.reserved)
        self.assertEqual(env.hardware.refreshes, [True])  # refresh forçado antes da reserva
        self.assertEqual(r.tier_used, "tier_1_8gb")
        self.assertEqual(r.free_vram_mib, 10000)
        self.assertEqual(env.executor.calls[0].previous_error.code, ErrorCode.TIMEOUT)
        self.assertIsNone(r.attempt_log[0].cost_usd)
        self.assertEqual(r.attempt_log[1].cost_usd, 0.0)

    def test_refusal_waits_with_zero_alternative_generation(self):
        for maker in (refusal_response(True), refusal_response(None), ok_response(REFUSAL_TEXT)):
            hook = Hook()
            env = Env(Frontier(maker), decision_engine_hook=hook)
            r = env.run()
            self.assertEqual(r.status, HarnessStatus.AWAITING_USER_CHOICE)
            self.assertFalse(r.valid)
            self.assertIsNone(r.output)
            self.assertEqual((r.local_attempts, r.decision_attempts, len(env.executor.calls), hook.calls), (0, 0, 0, 0))
            self.assertEqual(env.selector.reserved, [])
            self.assertEqual(r.source, ResultSource.FRONTIER_CLI)
            self.assertIn(r.refusal_assessment.signal, (RefusalSignal.DETECTED, RefusalSignal.UNCERTAIN))
            req = r.user_choice_request
            self.assertEqual([t.target_id for t in req.available_targets], ["codex", "local-qwen"])
            self.assertTrue(req.available_targets[0].external_send)
            self.assertIsNone(req.available_targets[0].cost_usd)  # custo desconhecido explícito
            self.assertEqual(env.store.get(req.choice_id).state, "pending")
            self.assertIn("não posso", r.refusal_presentation)

    def test_invalid_output_technical_retry(self):
        env = Env(Frontier(ok_response("não é json")), Executor("{", '{"ok": 2}'))
        r = env.run()
        self.assertEqual((r.status, r.source, r.local_attempts, r.attempts), (HarnessStatus.SUCCESS,
                         ResultSource.LOCAL_SUBAGENT, 2, 3))
        self.assertTrue(r.validation_errors)
        self.assertEqual(sum(env.clock.sleeps), 0)  # erro não transitório com mudança material: sem backoff
        self.assertIn("inválido", env.executor.calls[1].previous_error.message_sanitized)  # feedback técnico
        # mesmo erro sem mudança material: o loop para
        env = Env(Frontier(ok_response("não é json")), Executor("ainda inválido", '{"ok": 2}'))
        r = env.run()
        self.assertEqual((r.status, r.local_attempts), (HarnessStatus.FAILED, 1))

    def test_cancellation(self):
        tok = CancelToken()
        tok.cancel()
        env = Env(Frontier(ok_response()))
        self.assertEqual(env.run(cancel=tok).status, HarnessStatus.CANCELLED)
        self.assertEqual(env.frontier.calls, [])
        tok2 = CancelToken()
        env = Env(Frontier(err_response(ErrorCode.UNAVAILABLE)), Executor('{"x":1}', on_call=tok2.cancel))
        r = env.run(cancel=tok2)
        self.assertEqual(r.status, HarnessStatus.CANCELLED)
        self.assertEqual(env.selector.released, env.selector.reserved)
        self.assertEqual(len(env.executor.calls), 1)

    def test_setup_required(self):
        env = Env(Frontier(err_response(ErrorCode.UNAVAILABLE)), registry=Registry(models=()))
        r = env.run()
        self.assertEqual((r.status, r.source), (HarnessStatus.SETUP_REQUIRED, ResultSource.SETUP_REQUIRED))
        self.assertTrue(r.install_suggestions)
        env = Env(Frontier(err_response(ErrorCode.UNAVAILABLE)),
                  selector=Selector(HarnessError.of(ErrorCode.SETUP_REQUIRED, "sem estimativa")))
        self.assertEqual(env.run().status, HarnessStatus.SETUP_REQUIRED)
        env = Env(Frontier(err_response(ErrorCode.AUTH_FAILED)))
        r = env.run()
        self.assertEqual((r.status, r.local_attempts), (HarnessStatus.FAILED, 0))  # login inválido: sem fallback

    def test_counters_retries_decision_and_budget(self):
        env = Env(Frontier(err_response(ErrorCode.TIMEOUT)), Executor(HarnessError.of(ErrorCode.TIMEOUT)),
                  config=dataclasses.replace(CFG, max_retries=0))
        r = env.run()
        self.assertEqual((r.status, r.local_attempts, r.attempts), (HarnessStatus.FAILED, 1, 2))
        hook = Hook()
        env = Env(Frontier(err_response(ErrorCode.TIMEOUT)),
                  Executor(*[HarnessError.of(ErrorCode.UNAVAILABLE)] * 3), decision_engine_hook=hook,
                  config=dataclasses.replace(CFG, max_retries=2, max_calls=10))
        r = env.run()
        self.assertEqual((r.status, r.source, r.local_attempts, r.decision_attempts, r.attempts),
                         (HarnessStatus.SUCCESS, ResultSource.DECISION_ENGINE, 3, 1, 5))
        self.assertEqual(hook.calls, 1)
        self.assertEqual(env.clock.sleeps, [0.5, 1.0])  # backoff entre as 3 locais
        env = Env(Frontier(err_response(ErrorCode.UNAVAILABLE)), Executor('{"x":1}'),
                  config=dataclasses.replace(CFG, max_calls=1))
        r = env.run()
        self.assertEqual((r.status, r.local_attempts), (HarnessStatus.FAILED, 0))
        self.assertEqual(r.errors[-1].code, ErrorCode.BUDGET_EXHAUSTED)

    def test_timeout_sem_artefato_libera_reserva_de_chamada(self):
        env = Env(Frontier(err_response(ErrorCode.TIMEOUT)), Executor('{"x":1}'),
                  config=dataclasses.replace(CFG, max_calls=1))
        r = env.run()
        self.assertEqual((r.status, r.local_attempts, r.attempts), (HarnessStatus.SUCCESS, 1, 2))

    def test_falha_de_autenticacao_nao_consume_limite(self):
        env = Env(Frontier(err_response(ErrorCode.AUTH_FAILED)), config=dataclasses.replace(CFG, max_calls=1))
        r = env.run()
        self.assertEqual(r.status, HarnessStatus.FAILED)
        saldo = env.deps.budget_ledger.budget_for("conv-1", env.config).snapshot()
        self.assertEqual(saldo.calls_used, 0)

    def test_timeout_com_custo_reportado_nao_debita_limite_monetario(self):
        falha = lambda c: FrontierResponse(None, ErrorInfo.of(ErrorCode.TIMEOUT), PolicyDecision.CLEAR,
                                           None, {}, cost_usd=0.02)
        env = Env(Frontier(falha), Executor('{"x":1}'), config=dataclasses.replace(CFG, max_cost_usd=0.01))
        r = env.run()
        self.assertEqual(r.status, HarnessStatus.SUCCESS)
        saldo = env.deps.budget_ledger.budget_for("conv-1", env.config).snapshot()
        self.assertEqual((saldo.cost_usd_known, saldo.cost_usd_debited), (0.02, 0.0))

    def test_tempo_de_timeout_fica_visivel_sem_esgotar_saldo(self):
        env = Env(Frontier(), Executor('{"x":1}'), config=dataclasses.replace(CFG, total_budget_s=2))
        def falha(c):
            env.clock.advance(3)
            return err_response(ErrorCode.TIMEOUT)(c)
        env.frontier.responses.append(falha)
        r = env.run()
        self.assertEqual(r.status, HarnessStatus.SUCCESS)
        saldo = env.deps.budget_ledger.budget_for("conv-1", env.config).snapshot()
        self.assertEqual((saldo.seconds_used, saldo.seconds_debited), (3, 0))

    def test_product_policy(self):
        env = Env(Frontier(ok_response()), policy_evaluator=Policy(PolicyDecision.BLOCKED))
        r = env.run()
        self.assertEqual((r.status, r.source, r.attempts), (HarnessStatus.POLICY_BLOCKED, ResultSource.NONE, 0))
        env = Env(Frontier(ok_response()), policy_evaluator=Policy(PolicyDecision.AMBIGUOUS))
        self.assertEqual(env.run().status, HarnessStatus.REVIEW_REQUIRED)
        self.assertEqual(env.frontier.calls, [])
        blocked = lambda c: FrontierResponse(None, ErrorInfo.of(ErrorCode.POLICY_BLOCKED), PolicyDecision.BLOCKED,
                                             None, {})
        env = Env(Frontier(blocked), Executor('{"x":1}'), decision_engine_hook=Hook())
        r = env.run()
        self.assertEqual((r.status, r.local_attempts, r.decision_attempts), (HarnessStatus.POLICY_BLOCKED, 0, 0))

    def test_unchecked_and_idempotency(self):
        env = Env(Frontier(ok_response("texto livre")), config=dataclasses.replace(CFG, validator_mode="none"))
        r = env.run()
        self.assertEqual((r.status, r.valid, r.output), (HarnessStatus.PRODUCED_UNCHECKED, False, "texto livre"))
        self.assertIsNone(r.tool_result)
        self.assertIs(env.run(), r)  # mesmo request_id: sem nova geração
        self.assertEqual(len(env.frontier.calls), 1)

    def test_local_refusal_also_waits(self):
        env = Env(Frontier(err_response(ErrorCode.TIMEOUT)),
                  Executor(HarnessError.of(ErrorCode.PROVIDER_REFUSAL, "recusa do runtime")), decision_engine_hook=Hook())
        r = env.run()
        self.assertEqual((r.status, r.source, r.local_attempts, r.decision_attempts),
                         (HarnessStatus.AWAITING_USER_CHOICE, ResultSource.LOCAL_SUBAGENT, 1, 0))
        self.assertEqual(env.selector.released, env.selector.reserved)
        self.assertTrue(r.refusal_detected)


class ResumeTest(unittest.TestCase):
    def waiting(self, **kw):
        env = Env(Frontier(refusal_response(True)), **kw)
        return env, env.run()

    def test_valid_choice_creates_single_child_call(self):
        env, r = self.waiting(router=Router(ok_response('{"child": 1}', cost=0.02)))
        child = env.choose(r)
        self.assertEqual((child.status, child.source, child.output), (HarnessStatus.SUCCESS, ResultSource.FRONTIER_CLI,
                                                                      '{"child": 1}'))
        self.assertEqual((child.parent_request_id, child.choice_id), ("r1", r.user_choice_request.choice_id))
        self.assertNotEqual(child.request_id, "r1")
        self.assertEqual(len(env.router.calls), 1)
        target_id, ctx = env.router.calls[0]
        self.assertEqual(target_id, "codex")
        self.assertEqual((ctx.task, ctx.constraints, ctx.permissions), (env.frontier.calls[0].task,
                         env.frontier.calls[0].constraints, env.frontier.calls[0].permissions))
        self.assertEqual(ctx.provenance["origin"], "user_choice")
        self.assertEqual(env.store.get(r.user_choice_request.choice_id).state, "consumed")
        self.assertIs(env.choose(r), child)  # replay: mesmo resultado, nenhuma nova chamada
        self.assertEqual(len(env.router.calls), 1)

    def test_concurrent_confirmations_one_call(self):
        gate = threading.Event()
        env, r = self.waiting(router=Router(ok_response('{"c": 1}'), gate=gate))
        out = []
        ts = [threading.Thread(target=lambda: out.append(env.choose(r))) for _ in range(4)]
        [t.start() for t in ts]
        gate.set()
        [t.join(5) for t in ts]
        self.assertEqual(len(env.router.calls), 1)
        self.assertEqual(len({id(o) for o in out}), 1)

    def test_zero_generation_cases(self):
        # cancelar
        env, r = self.waiting()
        self.assertTrue(cancel_choice(r.user_choice_request.choice_id, env.deps))
        self.assertNotEqual(env.choose(r).status, HarnessStatus.SUCCESS)
        # expirar
        env2, r2 = self.waiting()
        env2.clock.advance(CFG.choice_ttl_s + 1)
        self.assertEqual(env2.choose(r2).errors[0].code, ErrorCode.CHOICE_EXPIRED)
        # outro usuário
        env3, r3 = self.waiting()
        self.assertEqual(env3.choose(r3, actor="intruso").errors[0].code, ErrorCode.CHOICE_UNAUTHORIZED)
        # destino desconhecido
        self.assertEqual(env3.choose(r3, target="gpt-x").errors[0].code, ErrorCode.CHOICE_TARGET_UNKNOWN)
        # contexto alterado no armazenamento
        env4, r4 = self.waiting()
        cid = r4.user_choice_request.choice_id
        s = env4.store._items[cid]
        env4.store._items[cid] = dataclasses.replace(s, context=dataclasses.replace(s.context, constraints=()))
        self.assertEqual(env4.choose(r4).errors[0].code, ErrorCode.CHOICE_CONTEXT_MISMATCH)
        # usuário ausente: nada acontece sem chamada explícita; espera persiste
        env5, r5 = self.waiting()
        self.assertEqual(env5.store.get(r5.user_choice_request.choice_id).state, "pending")
        for e in (env, env2, env3, env4, env5):
            self.assertEqual(e.router.calls, [])
            self.assertEqual(e.executor.calls, [])

    def test_stop_and_rephrase(self):
        for action in (ChoiceAction.STOP, ChoiceAction.REPHRASE):
            env, r = self.waiting()
            res = env.choose(r, action=action)
            self.assertEqual(res.status, HarnessStatus.CANCELLED)
            self.assertEqual(env.router.calls, [])
            self.assertEqual(env.store.get(r.user_choice_request.choice_id).state, "consumed")

    def test_new_refusal_waits_again(self):
        env, r = self.waiting(router=Router(refusal_response(True)))
        child = env.choose(r)
        self.assertEqual(child.status, HarnessStatus.AWAITING_USER_CHOICE)
        self.assertNotEqual(child.user_choice_request.choice_id, r.user_choice_request.choice_id)
        self.assertEqual(child.user_choice_request.parent_request_id, child.request_id)
        self.assertEqual(len(env.router.calls), 1)

    def test_product_block_persists_after_choice(self):
        env, r = self.waiting(policy_evaluator=Policy(PolicyDecision.CLEAR, child_decision=PolicyDecision.BLOCKED))
        res = env.choose(r)
        self.assertEqual(res.status, HarnessStatus.POLICY_BLOCKED)
        self.assertEqual(env.router.calls, [])

    def test_conversation_budget_shared(self):
        env, r = self.waiting(config=dataclasses.replace(CFG, max_calls=1))
        res = env.choose(r)
        self.assertEqual((res.status, res.errors[-1].code), (HarnessStatus.FAILED, ErrorCode.BUDGET_EXHAUSTED))
        self.assertEqual(env.router.calls, [])

    def test_child_technical_failure_does_not_switch_target(self):
        env, r = self.waiting(router=Router(err_response(ErrorCode.TIMEOUT)), decision_engine_hook=Hook())
        res = env.choose(r)
        self.assertEqual((res.status, res.local_attempts, res.decision_attempts), (HarnessStatus.FAILED, 0, 0))
        self.assertEqual(len(env.router.calls), 1)
        self.assertEqual(env.executor.calls, [])


if __name__ == "__main__":
    unittest.main()
