"""EXC-01: envelope de contexto, guardas de geração e consulta filha."""
import dataclasses
import unittest
from datetime import datetime, timedelta, timezone

from harness.contracts.config import HarnessConfig, Permissions
from harness.contracts.errors import ChoiceAction, ErrorCode, ErrorInfo, HarnessError, PolicyDecision
from harness.contracts.result import ChoiceTarget, UserChoice, UserChoiceRequest
from harness.execution.context import (
    authorize_generation, build_child_context, build_context, context_digests,
)

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
CFG = HarnessConfig(constraints=("responder em português", "sem dados pessoais"))


def request_for(ctx, **over):
    r, c, k = context_digests(ctx)
    base = dict(choice_id="ch-1", parent_request_id=ctx.request_id, request_digest=r, context_digest=c,
                constraints_digest=k, available_targets=(ChoiceTarget("codex", "Codex", "codex", None, True, None),),
                expires_at=NOW + timedelta(minutes=5), refusal_summary="recusa", owner_actor_id="u1")
    base.update(over)
    return UserChoiceRequest(**base)


CHOICE = UserChoice("ch-1", "u1", ChoiceAction.CONSULT_OTHER, "codex", NOW)


class ContextTest(unittest.TestCase):
    def code(self, fn):
        with self.assertRaises(HarnessError) as cm:
            fn()
        return cm.exception.info.code

    def test_authorized_context_accepted(self):
        ctx = build_context("req-1", "Explique a separação de poderes", "texto", CFG)
        self.assertEqual(ctx.constraints, CFG.constraints)
        self.assertEqual(ctx.permissions, {"generation": True, "tools": False, "code_execution": False,
                                           "network": False})
        self.assertEqual(ctx.policy_decision, PolicyDecision.CLEAR)
        self.assertEqual(ctx.provenance["origin"], "caller")
        authorize_generation(ctx)

    def test_missing_id_invalid_constraints(self):
        self.assertEqual(self.code(lambda: build_context("", "t", "", CFG)), ErrorCode.INVALID_RECORD)
        self.assertEqual(self.code(lambda: build_context("id com espaço", "t", "", CFG)), ErrorCode.INVALID_RECORD)
        self.assertEqual(self.code(lambda: build_context("r", "t", "", CFG, extra_constraints=("",))),
                         ErrorCode.INVALID_RECORD)
        self.assertEqual(self.code(lambda: build_context("r", "t", "", CFG, extra_constraints=("x" * 3000,))),
                         ErrorCode.INVALID_RECORD)
        self.assertEqual(self.code(lambda: build_context("r", "  ", "", CFG)), ErrorCode.INVALID_RECORD)
        self.assertEqual(self.code(lambda: build_context("r", "t", "", CFG,
                                                         previous_error=ErrorInfo.of(ErrorCode.POLICY_BLOCKED))),
                         ErrorCode.INVALID_RECORD)

    def test_policy_blocks_local_generation(self):
        blocked = build_context("r", "t", "", CFG, policy_decision=PolicyDecision.BLOCKED)
        ambiguous = build_context("r", "t", "", CFG, policy_decision=PolicyDecision.AMBIGUOUS)
        self.assertEqual(self.code(lambda: authorize_generation(blocked)), ErrorCode.POLICY_BLOCKED)
        self.assertEqual(self.code(lambda: authorize_generation(ambiguous)), ErrorCode.POLICY_AMBIGUOUS)
        no_mandate = HarnessConfig(permissions=Permissions(generation=False))
        self.assertEqual(self.code(lambda: build_context("r", "t", "", no_mandate)), ErrorCode.POLICY_BLOCKED)

    def test_child_context_preserves_everything_relevant(self):
        parent = build_context("req-1", "Compare dois sistemas eleitorais", "dados públicos", CFG)
        child = build_child_context(parent, request_for(parent), CHOICE, child_request_id="req-1.c1")
        self.assertEqual((child.task, child.data, child.constraints, child.permissions, child.policy_decision),
                         (parent.task, parent.data, parent.constraints, parent.permissions, parent.policy_decision))
        self.assertEqual((child.parent_request_id, child.choice_id), ("req-1", "ch-1"))
        self.assertEqual(child.provenance["origin"], "user_choice")
        self.assertEqual(child.provenance["target_id"], "codex")
        self.assertNotEqual(child.request_id, parent.request_id)

    def test_altered_digest_rejected(self):
        parent = build_context("req-1", "pergunta", "dados", CFG)
        req = request_for(parent)
        for altered in (dataclasses.replace(parent, data="dados alterados"),
                        dataclasses.replace(parent, constraints=("outra",)),
                        dataclasses.replace(parent, permissions={**parent.permissions, "tools": True}),
                        dataclasses.replace(parent, task="outra pergunta")):
            self.assertEqual(self.code(lambda a=altered: build_child_context(a, req, CHOICE, child_request_id="c")),
                             ErrorCode.CHOICE_CONTEXT_MISMATCH)
        self.assertEqual(self.code(lambda: build_child_context(parent, request_for(parent, constraints_digest="sha256:x"),
                                                               CHOICE, child_request_id="c")),
                         ErrorCode.CHOICE_CONTEXT_MISMATCH)

    def test_child_guards(self):
        parent = build_context("req-1", "p", "d", CFG)
        req = request_for(parent)
        self.assertEqual(self.code(lambda: build_child_context(parent, req, CHOICE, child_request_id="req-1")),
                         ErrorCode.CHOICE_INVALID)
        stop = UserChoice("ch-1", "u1", ChoiceAction.STOP, None, NOW)
        self.assertEqual(self.code(lambda: build_child_context(parent, req, stop, child_request_id="c")),
                         ErrorCode.CHOICE_INVALID)
        other = UserChoice("ch-2", "u1", ChoiceAction.CONSULT_OTHER, "codex", NOW)
        self.assertEqual(self.code(lambda: build_child_context(parent, req, other, child_request_id="c")),
                         ErrorCode.CHOICE_CONTEXT_MISMATCH)
        blocked = build_context("req-1", "p", "d", CFG, policy_decision=PolicyDecision.BLOCKED)
        self.assertEqual(self.code(lambda: build_child_context(blocked, request_for(blocked), CHOICE,
                                                               child_request_id="c")), ErrorCode.POLICY_BLOCKED)


if __name__ == "__main__":
    unittest.main()
