"""QLT-03: testes de contrato — implementações reais satisfazem os Protocols e o schema v2."""
import dataclasses
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness.contracts import protocols as P
from harness.contracts.config import HarnessConfig, RuntimeEndpoint
from harness.contracts.errors import (
    RECOVERABLE_CODES, SCHEMA_VERSION, ErrorCode, HarnessError, HarnessStatus, PolicyDecision, ResultSource,
)
from harness.contracts.result import (
    ChoiceTarget, HarnessResult, SubtaskContext, UserChoiceRequest,
)
from harness.execution.context import context_digests
from harness.execution.isolation import ContainerSandbox
from harness.execution.local import LocalSubagentExecutor
from harness.frontier.claude import ClaudeCliAdapter
from harness.frontier.codex import CodexCliAdapter
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import RefusalDetectorPipeline
from harness.hardware.cache import CachedHardwareProvider
from harness.hardware.cpu import CpuRamProvider
from harness.hardware.discovery import CompositeHardwareProvider
from harness.hardware.nvidia import NvidiaSmiProvider
from harness.hardware.unified import UnifiedMemoryProvider
from harness.integration.composition import DefaultTargetRouter, TrustedActorAuthenticator
from harness.integration.store import FileBudgetLedger, FileChoiceStore, FileIdempotencyStore
from harness.models.resolver import ResourceModelSelector
from harness.orchestration.harness import choice_digests
from harness.orchestration.retry import (
    IdempotencyRegistry, InMemoryBudgetLedger, InMemoryChoiceStore, TechnicalRetryPolicy,
)
from harness.runtimes.lmstudio import LMStudioAdapter
from harness.runtimes.ollama import OllamaAdapter
from harness.runtimes.provisioning import ProvisioningAdvisorImpl
from harness.runtimes.registry import UnifiedModelRegistry
from harness.runtimes.vllm import VLLMAdapter
from harness.telemetry.logging import JsonLogger
from harness.telemetry.metrics import InMemoryMetrics
from harness.validators.bash import BashSyntaxValidator
from harness.validators.functional import FunctionalTestValidator, SchemaDefinition, SchemaValidator
from harness.validators.json import JsonValidator
from harness.validators.python import PythonSyntaxValidator
from harness.validators.registry import ValidatorRegistryImpl

MANIFEST = Path(__file__).resolve().parents[3] / "backlog" / "harness-implementation" / "manifest.yaml"
if not MANIFEST.exists():
    # Projeto reestruturado: a seção policy do manifesto original vive como fixture do pacote.
    MANIFEST = Path(__file__).resolve().parents[1] / "fixtures" / "politica_manifesto.json"


class ProtocolConformanceTest(unittest.TestCase):
    def test_real_implementations_satisfy_protocols(self):
        cfg = HarnessConfig()
        det = RefusalDetectorPipeline(cfg.refusal_detector)
        runner = SubprocessRunner()
        ollama = OllamaAdapter(RuntimeEndpoint("o", "ollama", "http://127.0.0.1:11434"))
        with tempfile.TemporaryDirectory() as tmp:
            pairs = [
                (ClaudeCliAdapter(runner, det), P.FrontierAdapter), (CodexCliAdapter(runner, det), P.FrontierAdapter),
                (NvidiaSmiProvider(), P.HardwareProvider), (CpuRamProvider(), P.HardwareProvider),
                (UnifiedMemoryProvider(), P.HardwareProvider), (CompositeHardwareProvider([]), P.HardwareProvider),
                (CachedHardwareProvider(CpuRamProvider()), P.HardwareProvider),
                (ollama, P.RuntimeAdapter), (ollama, P.ClassifierBackend),
                (LMStudioAdapter(RuntimeEndpoint("l", "lmstudio", "http://127.0.0.1:1234")), P.RuntimeAdapter),
                (VLLMAdapter(RuntimeEndpoint("v", "vllm", "http://127.0.0.1:8000")), P.RuntimeAdapter),
                (UnifiedModelRegistry([ollama]), P.ModelRegistry), (ResourceModelSelector(), P.ModelSelector),
                (LocalSubagentExecutor(), P.LocalExecutor), (JsonValidator(), P.Validator),
                (PythonSyntaxValidator(), P.Validator), (BashSyntaxValidator(), P.Validator),
                (SchemaValidator(SchemaDefinition("s", "1", {"type": "object"})), P.Validator),
                (FunctionalTestValidator("f", ContainerSandbox("img"), command=["x"], test_files={}), P.Validator),
                (ValidatorRegistryImpl(), P.ValidatorRegistry), (TechnicalRetryPolicy(), P.RetryPolicy),
                (det, P.RefusalDetector), (ProvisioningAdvisorImpl(), P.ProvisioningAdvisor),
                (JsonLogger(io.StringIO()), P.StructuredLogger), (InMemoryMetrics(), P.MetricsSink),
                (ContainerSandbox("img"), P.Sandbox), (InMemoryChoiceStore(), P.ChoiceStore),
                (FileChoiceStore(Path(tmp)), P.ChoiceStore), (IdempotencyRegistry(), P.IdempotencyStore),
                (FileIdempotencyStore(Path(tmp)), P.IdempotencyStore), (InMemoryBudgetLedger(), P.BudgetLedger),
                (FileBudgetLedger(Path(tmp)), P.BudgetLedger), (TrustedActorAuthenticator("u"), P.ChoiceAuthenticator),
                (DefaultTargetRouter(cfg, runner, det, {}, P.SystemClock()), P.TargetRouter),
                (runner, P.ProcessRunner), (P.UrllibHttpTransport(), P.HttpTransport),
            ]
            for impl, proto in pairs:
                self.assertIsInstance(impl, proto, f"{type(impl).__name__} !~ {proto.__name__}")


class SchemaContractTest(unittest.TestCase):
    def test_transport_v2_and_v1_rejected(self):
        self.assertEqual(SCHEMA_VERSION, 2)
        r = HarnessResult("r", HarnessStatus.FAILED, ResultSource.NONE)
        self.assertEqual(json.loads(r.to_json())["schema_version"], 2)
        for bad in (1, 3, None):
            with self.assertRaises(HarnessError):
                HarnessResult.from_dict({**r.to_dict(), "schema_version": bad})
        with self.assertRaises(HarnessError):
            HarnessConfig.from_dict({**HarnessConfig().to_dict(), "schema_version": 1})

    def test_result_fields_match_contract(self):
        required = {"schema_version", "request_id", "status", "source", "model", "output", "valid", "validation_level",
                    "attempts", "frontier_attempts", "local_attempts", "decision_attempts", "tier_used",
                    "free_vram_mib", "refusal_detected", "errors", "validation_errors", "install_suggestions",
                    "duration_ms", "refusal_assessment", "user_choice_request"}
        self.assertTrue(required <= {f.name for f in dataclasses.fields(HarnessResult)})
        self.assertEqual({s.value for s in HarnessStatus},
                         {"success", "produced_unchecked", "awaiting_user_choice", "policy_blocked",
                          "review_required", "setup_required", "failed", "cancelled"})

    def test_recoverable_allowlist_matches_manifest(self):
        if not MANIFEST.exists():
            self.skipTest("manifesto do pacote não disponível nesta árvore")
        policy = json.loads(MANIFEST.read_text())["policy"]
        self.assertEqual({c.value for c in RECOVERABLE_CODES}, set(policy["recoverable_allowlist"]))
        self.assertFalse(policy["automatic_fallback_on_policy_refusal"])

    def test_digest_scheme_identical_between_exc01_and_orc04(self):
        ctx = SubtaskContext("r1", "pergunta", "dados", ("c1", "c2"), {"generation": True, "tools": False},
                             PolicyDecision.CLEAR, provenance={"origin": "caller"})
        self.assertEqual(context_digests(ctx), choice_digests(ctx))
        other = dataclasses.replace(ctx, constraints=("c1",))
        self.assertNotEqual(context_digests(other)[2], choice_digests(ctx)[2])

    def test_choice_request_v2_round_trip(self):
        req = UserChoiceRequest("c", "r", "sha256:a", "sha256:b", "sha256:c",
                                (ChoiceTarget("t", "T", "codex", None, True, None),),
                                datetime.now(timezone.utc) + timedelta(minutes=1), "recusa")
        self.assertEqual(UserChoiceRequest.from_dict(json.loads(req.to_json())), req)


if __name__ == "__main__":
    unittest.main()
