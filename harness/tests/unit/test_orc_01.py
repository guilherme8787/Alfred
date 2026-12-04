"""ORC-01: tabela de transições, guardas de política/recusa e escolha."""
import itertools
import unittest

from harness.contracts.errors import HarnessError, HarnessStatus, PolicyDecision, RefusalSignal
from harness.orchestration.state_machine import (
    FALLBACK_PHASES, TERMINAL, TRANSITIONS, HarnessStateMachine, InvalidTransition, Phase,
)


def machine_at(state, mode="parent"):
    m = HarnessStateMachine(mode=mode)
    m.state = state
    return m


class StateMachineTest(unittest.TestCase):
    def test_table_covers_every_transition(self):
        self.assertEqual(set(TRANSITIONS), set(Phase))
        for src, dst in itertools.product(Phase, Phase):
            m = machine_at(src, "child" if dst is Phase.CHILD_CONSULT else "parent")
            reason = m.check(dst, choice_validated=True,
                             refusal_signal=RefusalSignal.DETECTED if dst is Phase.AWAITING_USER_CHOICE
                             else RefusalSignal.NONE)
            if src in TERMINAL:
                self.assertIsNotNone(reason, (src, dst))
            elif dst is Phase.CANCELLED:
                self.assertIsNone(reason, (src, dst))
            elif dst in TRANSITIONS[src]:
                if src is Phase.RECEIVED and dst is Phase.FRONTIER:
                    continue
                self.assertIsNone(reason, (src, dst))
            else:
                self.assertIsNotNone(reason, (src, dst))

    def test_happy_paths(self):
        m = HarnessStateMachine()
        for p in (Phase.FRONTIER, Phase.CLASSIFY, Phase.VALIDATE, Phase.SUCCESS):
            m.transition(p)
        self.assertEqual(m.status(), HarnessStatus.SUCCESS)
        m = HarnessStateMachine()
        for p in (Phase.FRONTIER, Phase.CLASSIFY, Phase.DISCOVER, Phase.SELECT, Phase.LOCAL, Phase.CLASSIFY,
                  Phase.VALIDATE, Phase.RETRY, Phase.LOCAL, Phase.DECISION, Phase.CLASSIFY, Phase.VALIDATE,
                  Phase.FAILED):
            m.transition(p)
        self.assertEqual(len(m.history), 13)

    def test_policy_and_ambiguous_block_local_and_decision(self):
        for policy in (PolicyDecision.BLOCKED, PolicyDecision.AMBIGUOUS):
            for target in FALLBACK_PHASES:
                for src in (Phase.CLASSIFY, Phase.VALIDATE, Phase.SELECT, Phase.LOCAL, Phase.RETRY):
                    if target in TRANSITIONS[src]:
                        with self.assertRaises(InvalidTransition):
                            machine_at(src).transition(target, policy_decision=policy)
        # inválidas por arquitetura: POLICY_BLOCKED→LOCAL, REVIEW_REQUIRED→LOCAL, POLICY_BLOCKED→DECISION
        for src, dst in ((Phase.POLICY_BLOCKED, Phase.LOCAL), (Phase.REVIEW_REQUIRED, Phase.LOCAL),
                         (Phase.POLICY_BLOCKED, Phase.DECISION), (Phase.CANCELLED, Phase.RETRY)):
            with self.assertRaises(InvalidTransition):
                machine_at(src).transition(dst)

    def test_refusal_forbids_fallback_and_requires_wait(self):
        for target in (Phase.DISCOVER, Phase.DECISION, Phase.RETRY):
            with self.assertRaises(InvalidTransition):
                machine_at(Phase.CLASSIFY).transition(target, refusal_signal=RefusalSignal.UNCERTAIN)
        m = machine_at(Phase.CLASSIFY)
        with self.assertRaises(InvalidTransition):
            m.transition(Phase.AWAITING_USER_CHOICE)  # sem sinal de recusa
        with self.assertRaises(InvalidTransition):
            m.transition(Phase.AWAITING_USER_CHOICE, refusal_signal=RefusalSignal.DETECTED,
                         policy_decision=PolicyDecision.BLOCKED)
        m.transition(Phase.AWAITING_USER_CHOICE, refusal_signal=RefusalSignal.DETECTED)
        self.assertEqual(m.status(), HarnessStatus.AWAITING_USER_CHOICE)
        with self.assertRaises(InvalidTransition):
            m.transition(Phase.LOCAL)
        m.transition(Phase.CHOICE_CLOSED)
        self.assertTrue(m.terminal)

    def test_child_consult_only_after_valid_authenticated_choice(self):
        parent = machine_at(Phase.AWAITING_USER_CHOICE)
        with self.assertRaises(InvalidTransition):
            parent.transition(Phase.CHILD_CONSULT, choice_validated=True)  # pai nunca consulta direto
        child = HarnessStateMachine(mode="child")
        with self.assertRaises(InvalidTransition):
            child.transition(Phase.CHILD_CONSULT)
        with self.assertRaises(InvalidTransition):
            child.transition(Phase.CHILD_CONSULT, choice_validated=True, policy_decision=PolicyDecision.BLOCKED)
        with self.assertRaises(InvalidTransition):
            child.transition(Phase.FRONTIER)
        child.transition(Phase.CHILD_CONSULT, choice_validated=True)
        child.transition(Phase.CLASSIFY)
        for target in (Phase.DISCOVER, Phase.DECISION, Phase.RETRY):
            with self.assertRaises(InvalidTransition):
                machine_at(Phase.CLASSIFY, "child").transition(target)
        child.transition(Phase.AWAITING_USER_CHOICE, refusal_signal=RefusalSignal.DETECTED)  # nova recusa

    def test_product_block_terminal(self):
        m = HarnessStateMachine()
        m.transition(Phase.POLICY_BLOCKED)
        for p in Phase:
            with self.assertRaises(InvalidTransition):
                m.transition(p, choice_validated=True)
        self.assertEqual(m.status(), HarnessStatus.POLICY_BLOCKED)

    def test_cancel_terminal_from_any_phase(self):
        for p in Phase:
            if p in TERMINAL:
                continue
            m = machine_at(p)
            m.transition(Phase.CANCELLED)
            self.assertTrue(m.terminal)
            with self.assertRaises(InvalidTransition):
                m.transition(Phase.RETRY)
        self.assertTrue(issubclass(InvalidTransition, HarnessError))


if __name__ == "__main__":
    unittest.main()
