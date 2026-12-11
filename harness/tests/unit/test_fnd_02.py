"""FND-02: HarnessConfig imutável, serializável e validado."""
import dataclasses
import json
import unittest

from harness.contracts.config import (
    ChoiceTargetConfig, HarnessConfig, ModelRequirements, Permissions, RefusalDetectorConfig,
    RuntimeEndpoint, is_loopback_url,
)
from harness.contracts.errors import CliKind, ErrorCode, HarnessError, Tier, ValidatorMode


def _full_config():
    return HarnessConfig(
        cli=CliKind.CODEX, tier=Tier.TIER_2_16GB, max_retries=1, timeout_s=30, total_budget_s=90,
        max_calls=4, max_cost_usd=0.5, validator_mode=ValidatorMode.JSON, validator_id="schema.v1",
        runtime_endpoints=(RuntimeEndpoint("ollama-local", "ollama", "http://127.0.0.1:11434",
                                           models=("qwen2.5:1.5b",)),
                           RuntimeEndpoint("vllm", "vllm", "http://localhost:8000", api_key_env="VLLM_KEY")),
        model_requirements=ModelRequirements(8192, ("json",), "q4_K_M", 6000),
        constraints=("responder em português", "sem dados pessoais"),
        permissions=Permissions(generation=True, tools=False),
        refusal_detector=RefusalDetectorConfig(model_id="qwen2.5:1.5b", endpoint_id="ollama-local",
                                               timeout_s=5, confidence_threshold=0.9),
        choice_ttl_s=600,
        choice_targets=(ChoiceTargetConfig("codex", "frontier_cli", "Codex CLI", True, cli=CliKind.CODEX),
                        ChoiceTargetConfig("local-qwen", "local_runtime", "Qwen local", False,
                                           endpoint_id="ollama-local", model_id="qwen2.5:7b",
                                           cost_per_call_usd=0.0)),
    )


class ConfigTest(unittest.TestCase):
    def assertInvalid(self, fn, code=ErrorCode.INVALID_CONFIG):
        with self.assertRaises(HarnessError) as cm:
            fn()
        self.assertEqual(cm.exception.info.code, code)
        return cm.exception

    def test_explicit_defaults(self):
        c = HarnessConfig()
        self.assertEqual((c.schema_version, c.cli, c.tier, c.max_retries, c.timeout_s, c.total_budget_s,
                          c.max_calls, c.max_output_bytes), (2, CliKind.CLAUDE, Tier.AUTO, 2, 120.0, None, None,
                                                             1048576))
        self.assertTrue(c.permissions.generation)
        self.assertFalse(c.permissions.tools)
        self.assertIsNone(c.refusal_detector.model_id)  # sem instalação/uso implícito de classificador
        self.assertEqual(c.max_local_calls, 3)
        self.assertIsNone(c.max_cost_usd)

    def test_round_trip_json(self):
        c = _full_config()
        text = c.to_json()
        self.assertEqual(HarnessConfig.from_json(text), c)
        self.assertEqual(json.loads(text)["schema_version"], 2)
        self.assertEqual(json.loads(text)["choice_targets"][1]["cost_per_call_usd"], 0.0)
        self.assertIsNone(json.loads(text)["choice_targets"][0]["cost_per_call_usd"])

    def test_immutable(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            HarnessConfig().max_retries = 9

    def test_negative_retries_zero_timeout_rejected(self):
        self.assertInvalid(lambda: HarnessConfig(max_retries=-1))
        self.assertInvalid(lambda: HarnessConfig(timeout_s=0))
        self.assertInvalid(lambda: HarnessConfig(total_budget_s=-5))
        self.assertInvalid(lambda: HarnessConfig(max_calls=0))
        self.assertInvalid(lambda: HarnessConfig(max_output_bytes=0))
        self.assertInvalid(lambda: HarnessConfig(max_retries=True))
        self.assertInvalid(lambda: HarnessConfig(timeout_s=float("nan")))

    def test_remote_endpoint_rejected(self):
        for url in ("http://10.0.0.5:11434", "https://api.example.com", "http://user:pw@127.0.0.1:1",
                    "ftp://127.0.0.1", "http://127.0.0.1:11434/?x=1", "http://localhost.evil.com",
                    "http://127.0.0.1:99999"):
            self.assertFalse(is_loopback_url(url), url)
            self.assertInvalid(lambda u=url: RuntimeEndpoint("e", "ollama", u))
        self.assertTrue(is_loopback_url("http://[::1]:8000"))
        self.assertTrue(is_loopback_url("http://127.0.0.2:8000"))

    def test_enums_and_unknown_fields(self):
        data = HarnessConfig().to_dict()
        self.assertInvalid(lambda: HarnessConfig.from_dict({**data, "cli": "gemini"}))
        self.assertInvalid(lambda: HarnessConfig.from_dict({**data, "tier": "tier_9"}))
        self.assertInvalid(lambda: HarnessConfig.from_dict({**data, "surprise": 1}))
        self.assertInvalid(lambda: HarnessConfig.from_dict({**data, "permissions": {"generation": True,
                                                                                     "sudo": True}}))
        self.assertInvalid(lambda: HarnessConfig.from_json("{not json"))

    def test_v1_rejected(self):
        data = HarnessConfig().to_dict()
        self.assertInvalid(lambda: HarnessConfig.from_dict({**data, "schema_version": 1}),
                           ErrorCode.UNSUPPORTED_SCHEMA)
        data.pop("schema_version")
        self.assertInvalid(lambda: HarnessConfig.from_dict(data), ErrorCode.UNSUPPORTED_SCHEMA)

    def test_callbacks_never_in_config(self):
        self.assertInvalid(lambda: HarnessConfig(constraints=(lambda: "x",)))
        self.assertInvalid(lambda: HarnessConfig(validator_id=print))
        self.assertInvalid(lambda: HarnessConfig(permissions=lambda: None))
        for f in dataclasses.fields(HarnessConfig):
            self.assertFalse(callable(getattr(HarnessConfig(), f.name)) and not isinstance(
                getattr(HarnessConfig(), f.name), (str, int, float, tuple)), f.name)

    def test_custom_validator_requires_trusted_id(self):
        self.assertInvalid(lambda: HarnessConfig(validator_mode=ValidatorMode.CUSTOM))
        self.assertInvalid(lambda: HarnessConfig(validator_mode="custom", validator_id="os.system('x')"))
        HarnessConfig(validator_mode="custom", validator_id="meu.validador")

    def test_api_key_is_env_name_not_secret(self):
        self.assertInvalid(lambda: RuntimeEndpoint("e", "vllm", "http://127.0.0.1:8000",
                                                   api_key_env="sk-123secret"))

    def test_detector_targets_and_shared_budget(self):
        c = _full_config()
        self.assertEqual(c.refusal_detector.timeout_s, 5)
        self.assertEqual(c.refusal_detector.confidence_threshold, 0.9)
        self.assertEqual(c.choice_ttl_s, 600)
        self.assertEqual(c.max_cost_usd, 0.5)
        self.assertEqual(c.target("codex").cli, CliKind.CODEX)
        self.assertIsNone(c.target("inexistente"))
        # inválidos
        self.assertInvalid(lambda: RefusalDetectorConfig(confidence_threshold=1.5))
        self.assertInvalid(lambda: RefusalDetectorConfig(confidence_threshold=0.1))
        self.assertInvalid(lambda: RefusalDetectorConfig(timeout_s=0))
        self.assertInvalid(lambda: RefusalDetectorConfig(model_id="m"))  # sem endpoint
        self.assertInvalid(lambda: RefusalDetectorConfig(semantic_scope="never"))
        self.assertInvalid(lambda: HarnessConfig(choice_ttl_s=0))
        self.assertInvalid(lambda: HarnessConfig(max_cost_usd=-1))
        self.assertInvalid(lambda: HarnessConfig(refusal_detector=RefusalDetectorConfig(
            model_id="m", endpoint_id="nao-listado")))
        # destinos honestos sobre envio externo e vinculados à allowlist
        self.assertInvalid(lambda: ChoiceTargetConfig("c", "frontier_cli", "Claude", False, cli="claude"))
        self.assertInvalid(lambda: ChoiceTargetConfig("c", "frontier_cli", "Claude", True))
        self.assertInvalid(lambda: HarnessConfig(choice_targets=(
            ChoiceTargetConfig("l", "local_runtime", "L", False, endpoint_id="x", model_id="m"),)))
        dup = ChoiceTargetConfig("c", "frontier_cli", "C", True, cli="claude")
        self.assertInvalid(lambda: HarnessConfig(choice_targets=(dup, dup)))


if __name__ == "__main__":
    unittest.main()
