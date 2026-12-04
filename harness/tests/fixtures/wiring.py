"""Montagem com componentes REAIS do harness; só processos/HTTP externos são fakes locais."""
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from harness.contracts.config import ChoiceTargetConfig, HarnessConfig, ModelRequirements, ResourcePolicy, \
    RuntimeEndpoint
from harness.contracts.errors import ValidatorMode
from harness.contracts.protocols import HarnessDependencies, SystemClock
from harness.contracts.result import Device, HardwareInventory
from harness.execution.local import LocalSubagentExecutor
from harness.frontier.claude import ClaudeCliAdapter
from harness.frontier.codex import CodexCliAdapter
from harness.frontier.executor import SubprocessRunner
from harness.frontier.failures import ProcessTreeTerminator, RefusalDetectorPipeline
from harness.hardware.cache import CachedHardwareProvider
from harness.integration.composition import DefaultTargetRouter, FenceAwareValidator, TrustedActorAuthenticator
from harness.models.reservations import ReservationManager
from harness.models.resolver import ResourceModelSelector
from harness.orchestration.retry import IdempotencyRegistry, InMemoryBudgetLedger, InMemoryChoiceStore, \
    TechnicalRetryPolicy
from harness.runtimes.ollama import OllamaAdapter
from harness.runtimes.provisioning import ProvisioningAdvisorImpl
from harness.runtimes.registry import ModelOverride, UnifiedModelRegistry
from harness.telemetry.logging import JsonLogger
from harness.telemetry.metrics import InMemoryMetrics
from harness.validators.bash import BashSyntaxValidator
from harness.validators.json import JsonValidator
from harness.validators.python import PythonSyntaxValidator
from harness.validators.registry import ValidatorRegistryImpl


class FixedHardware:
    def __init__(self, free_mib: int = 10000) -> None:
        self.free_mib = free_mib
        self.refreshes = 0

    def inventory(self, *, refresh, deadline):
        self.refreshes += 1
        return HardwareInventory((Device("gpu:0", "gpu", self.free_mib, 12288, "fixture"),), 8, 16000, None,
                                 datetime.now(timezone.utc))


def config(ollama_url: str, **over) -> HarnessConfig:
    base = dict(
        cli="claude", validator_mode=ValidatorMode.JSON, timeout_s=10, total_budget_s=60, max_calls=8,
        constraints=("Responder em português", "Não revelar dados pessoais"),
        runtime_endpoints=(RuntimeEndpoint("ollama-local", "ollama", ollama_url),),
        model_requirements=ModelRequirements(estimated_memory_mib=4000),
        resources=ResourcePolicy(memory_margin_mib=500, kv_cache_mib_per_1k_tokens=50, allow_cpu=False),
        choice_targets=(ChoiceTargetConfig("codex", "frontier_cli", "Codex CLI", True, cli="codex"),
                        ChoiceTargetConfig("ollama-qwen", "local_runtime", "Qwen local", False,
                                           endpoint_id="ollama-local", model_id="qwen2.5:7b", cost_per_call_usd=0.0)))
    base.update(over)
    return HarnessConfig(**base)


class Wired:
    def __init__(self, cfg: HarnessConfig, claude: Path, codex: Path, *, actor: Optional[str] = "u1",
                 hook=None, policy=None, detector_backend=None, hardware=None) -> None:
        self.config = cfg
        self.clock = SystemClock()
        self.log = io.StringIO()
        self.runner = SubprocessRunner(terminator=ProcessTreeTerminator(0.2), clock=self.clock)
        self.detector = RefusalDetectorPipeline(cfg.refusal_detector, detector_backend, self.clock)
        self.ollama = OllamaAdapter(cfg.runtime_endpoints[0], clock=self.clock)
        self.registry = UnifiedModelRegistry([self.ollama], overrides={
            "ollama/ollama-local/qwen2.5:7b": ModelOverride(estimated_memory_mib=4000)})
        self.selector = ResourceModelSelector(ReservationManager(self.clock, ttl_s=60), self.clock)
        self.metrics = InMemoryMetrics()
        self.hardware = hardware or FixedHardware()
        self.store = InMemoryChoiceStore()
        self.frontiers = {"claude": ClaudeCliAdapter(self.runner, self.detector, executable=str(claude)),
                          "codex": CodexCliAdapter(self.runner, self.detector, executable=str(codex))}
        validators = ValidatorRegistryImpl({
            ValidatorMode.JSON: FenceAwareValidator(ValidatorMode.JSON, JsonValidator()),
            ValidatorMode.PYTHON: FenceAwareValidator(ValidatorMode.PYTHON, PythonSyntaxValidator()),
            ValidatorMode.BASH: FenceAwareValidator(ValidatorMode.BASH, BashSyntaxValidator())})
        self.deps = HarnessDependencies(
            frontier=self.frontiers[cfg.cli.value], hardware=CachedHardwareProvider(self.hardware, ttl_s=30),
            registry=self.registry, selector=self.selector, local_executor=LocalSubagentExecutor(clock=self.clock),
            validator_registry=validators, retry_policy=TechnicalRetryPolicy(base_delay_s=0.01, max_delay_s=0.05),
            refusal_detector=self.detector, decision_engine_hook=hook, logger=JsonLogger(self.log, self.clock),
            metrics=self.metrics, clock=self.clock, policy_evaluator=policy,
            provisioning=ProvisioningAdvisorImpl(self.registry), budget_ledger=InMemoryBudgetLedger(),
            idempotency=IdempotencyRegistry(), choice_store=self.store,
            authenticator=TrustedActorAuthenticator(actor),
            target_router=DefaultTargetRouter(cfg, self.runner, self.detector, {"ollama-local": self.ollama},
                                              self.clock, frontier_factory=lambda cli: self.frontiers[cli.value]))
