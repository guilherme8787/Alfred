"""ORC-02: retries, budget compartilhado, idempotência e escolha atômica."""
import threading
import unittest
from datetime import timedelta

from harness.contracts.config import HarnessConfig
from harness.contracts.errors import ErrorCode, ErrorInfo, HarnessError, HarnessStatus, PolicyDecision, ResultSource
from harness.contracts.protocols import (
    Budget, BudgetLedger, CancelToken, ChoiceStore, IdempotencyStore, ManualClock, RetryPolicy, StoredChoice,
)
from harness.contracts.result import ChoiceTarget, HarnessResult, SubtaskContext, UserChoiceRequest
from harness.orchestration.retry import (
    ExecutionBudget, IdempotencyRegistry, InMemoryBudgetLedger, InMemoryChoiceStore, TechnicalRetryPolicy,
    error_fingerprint, wait_backoff,
)

E = ErrorInfo.of
P = TechnicalRetryPolicy(base_delay_s=1, max_delay_s=8)


def stored(choice_id="c1"):
    clock = ManualClock()
    ctx = SubtaskContext("r1", "t", "d", ("c",), {"generation": True}, PolicyDecision.CLEAR)
    req = UserChoiceRequest(choice_id, "r1", "sha256:a", "sha256:b", "sha256:c",
                            (ChoiceTarget("codex", "Codex", "codex", None, True, None),),
                            clock.now() + timedelta(minutes=5), "recusa", owner_actor_id="u1")
    return StoredChoice(req, ctx, HarnessConfig())


class RetryPolicyTest(unittest.TestCase):
    def decide(self, err, attempts, max_retries=2, remaining=100, change=False):
        return P.decide(err, local_attempts=attempts, max_retries=max_retries, remaining_s=remaining,
                        material_change=change)

    def test_max_retries_zero_limits_to_one_local(self):
        self.assertIsInstance(P, RetryPolicy)
        self.assertFalse(self.decide(E(ErrorCode.TIMEOUT), 1, max_retries=0).retry)
        self.assertTrue(self.decide(E(ErrorCode.TIMEOUT), 1, max_retries=2).retry)
        self.assertTrue(self.decide(E(ErrorCode.TIMEOUT), 2, max_retries=2).retry)
        self.assertFalse(self.decide(E(ErrorCode.TIMEOUT), 3, max_retries=2).retry)  # 1+2 chamadas no máximo

    def test_budget_boundary_and_backoff(self):
        d1, d2, d3 = (self.decide(E(ErrorCode.UNAVAILABLE), n) for n in (1, 2, 3))
        self.assertEqual((d1.delay_s, d2.delay_s), (1.0, 2.0))
        self.assertFalse(self.decide(E(ErrorCode.UNAVAILABLE), 1, remaining=1.0).retry)  # espera == restante
        self.assertTrue(self.decide(E(ErrorCode.UNAVAILABLE), 1, remaining=1.01).retry)
        self.assertEqual(TechnicalRetryPolicy(base_delay_s=4, max_delay_s=5).decide(
            E(ErrorCode.TIMEOUT), local_attempts=2, max_retries=9, remaining_s=99, material_change=False).delay_s, 5)

    def test_retry_after(self):
        d = self.decide(E(ErrorCode.RATE_LIMIT, retry_after_s=6), 1)
        self.assertEqual((d.retry, d.delay_s), (True, 6.0))
        self.assertFalse(self.decide(E(ErrorCode.RATE_LIMIT, retry_after_s=60), 1, remaining=30).retry)

    def test_cancel_interrupts_wait(self):
        clock = ManualClock()
        tok = CancelToken()
        self.assertTrue(wait_backoff(2, clock, tok))
        self.assertEqual(clock.sleeps, [2])
        tok.cancel()
        self.assertFalse(wait_backoff(2, clock, tok))
        self.assertEqual(clock.sleeps, [2])

    def test_same_error_without_change_stops_loop(self):
        err = E(ErrorCode.INVALID_ARTIFACT, "JSON inválido linha 1")
        self.assertFalse(self.decide(err, 1, change=False).retry)
        self.assertTrue(self.decide(err, 1, change=True).retry)
        self.assertNotEqual(error_fingerprint(err), error_fingerprint(E(ErrorCode.INVALID_ARTIFACT, "outra")))
        for code in (ErrorCode.POLICY_BLOCKED, ErrorCode.PROVIDER_REFUSAL, ErrorCode.CANCELLED, ErrorCode.AUTH_FAILED,
                     ErrorCode.UNKNOWN):
            self.assertFalse(self.decide(E(code), 1, change=True).retry, code)


class BudgetTest(unittest.TestCase):
    def test_custo_observado_sem_debito_nao_bloqueia(self):
        b = ExecutionBudget(total_budget_s=None, max_calls=None, max_cost_usd=0.01)
        b.record_cost(0.02, debit=False)
        self.assertTrue(b.try_start_call("local"))
        snap = b.snapshot()
        self.assertEqual((snap.cost_usd_known, snap.cost_usd_debited), (0.02, 0.0))
        self.assertEqual(ExecutionBudget.from_snapshot(snap).snapshot(), snap)

    def test_tempo_observado_sem_debito_nao_esgota(self):
        b = ExecutionBudget(total_budget_s=1, max_calls=None)
        b.charge_time(3, debit=False)
        self.assertEqual(b.remaining_s(), 1)
        self.assertEqual((b.snapshot().seconds_used, b.snapshot().seconds_debited), (3, 0))
        b.charge_time(1)
        self.assertFalse(b.try_start_call("local"))

    def test_unlimited_budget_still_records_usage(self):
        cfg = HarnessConfig(max_calls=None, total_budget_s=None)
        b = ExecutionBudget.from_config(cfg)
        for _ in range(8):
            self.assertTrue(b.try_start_call("local"))
        b.charge_time(900)
        snap = b.snapshot()
        self.assertEqual((snap.calls_used, snap.seconds_used), (8, 900))
        self.assertIsNone(snap.max_calls)
        self.assertIsNone(snap.total_budget_s)
        self.assertTrue(b.try_start_call("local"))

    def test_shared_between_parent_and_child(self):
        ledger = InMemoryBudgetLedger()
        cfg = HarnessConfig(max_calls=2, total_budget_s=10, max_cost_usd=1.0)
        parent = ledger.budget_for("conv-1", cfg)
        self.assertIsInstance(parent, Budget)
        self.assertIsInstance(ledger, BudgetLedger)
        self.assertTrue(parent.try_start_call("frontier"))
        child = ledger.budget_for("conv-1", cfg)  # mesmo saldo, não reinicia por request_id novo
        self.assertIs(child, parent)
        self.assertTrue(child.try_start_call("child"))
        self.assertFalse(child.try_start_call("child"))
        self.assertTrue(ledger.budget_for("conv-2", cfg).try_start_call("frontier"))

    def test_time_and_cost(self):
        b = ExecutionBudget(total_budget_s=10, max_calls=10, max_cost_usd=0.10)
        b.charge_time(9.5)
        self.assertAlmostEqual(b.remaining_s(), 0.5)
        b.record_cost(None)
        self.assertIsNone(b.cost_summary())  # desconhecido não vira zero
        self.assertEqual(b.snapshot().unknown_cost_calls, 1)
        b.record_cost(0.08)
        self.assertFalse(b.try_start_call("x", expected_cost_usd=0.05))
        self.assertTrue(b.try_start_call("x", expected_cost_usd=0.01))
        b.charge_time(1)
        self.assertFalse(b.try_start_call("x"))
        restored = ExecutionBudget.from_snapshot(b.snapshot())
        self.assertEqual(restored.snapshot(), b.snapshot())

    def test_concurrent_calls_never_exceed_max(self):
        b = ExecutionBudget(total_budget_s=100, max_calls=5)
        wins = []
        ts = [threading.Thread(target=lambda: wins.append(b.try_start_call("x"))) for _ in range(50)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(wins), 5)


class IdempotencyAndChoiceTest(unittest.TestCase):
    def test_dedup_and_concurrency(self):
        reg = IdempotencyRegistry()
        self.assertIsInstance(reg, IdempotencyStore)
        calls = []
        gate = threading.Event()

        def fn():
            calls.append(1)
            gate.wait(2)
            return HarnessResult("r", HarnessStatus.FAILED, ResultSource.NONE)
        out = []
        ts = [threading.Thread(target=lambda: out.append(reg.run_once("r", fn))) for _ in range(5)]
        [t.start() for t in ts]
        gate.set()
        [t.join() for t in ts]
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(o is out[0] for o in out))
        self.assertIs(reg.run_once("r", fn), out[0])  # replay

    def test_exception_not_cached(self):
        reg = IdempotencyRegistry()
        with self.assertRaises(RuntimeError):
            reg.run_once("k", lambda: (_ for _ in ()).throw(RuntimeError()))
        self.assertEqual(reg.run_once("k", lambda: HarnessResult("k", "failed", "none")).status, HarnessStatus.FAILED)

    def test_atomic_choice_consumption_replay_and_concurrency(self):
        store = InMemoryChoiceStore()
        self.assertIsInstance(store, ChoiceStore)
        store.save(stored())
        with self.assertRaises(HarnessError):
            store.save(stored())
        wins = []
        ts = [threading.Thread(target=lambda: wins.append(store.consume("c1", actor_id="u1").won)) for _ in range(10)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(wins), 1)
        res = HarnessResult("child", HarnessStatus.FAILED, ResultSource.NONE)
        store.complete("c1", res)
        replay = store.consume("c1", actor_id="u1")
        self.assertFalse(replay.won)
        self.assertIs(replay.stored.child_result, res)
        self.assertFalse(store.cancel("c1"))

    def test_cancel_revokes_pending_choice(self):
        store = InMemoryChoiceStore()
        store.save(stored("c2"))
        self.assertTrue(store.cancel("c2"))
        self.assertFalse(store.consume("c2", actor_id="u1").won)
        store.save(stored("c3"))
        self.assertTrue(store.expire("c3"))
        self.assertFalse(store.consume("c3", actor_id="u1").won)
        self.assertFalse(store.consume("inexistente", actor_id="u1").won)


if __name__ == "__main__":
    unittest.main()
