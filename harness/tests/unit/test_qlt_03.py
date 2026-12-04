"""QLT-03 (meta): matriz completa offline, sem rede/GPU por padrão, E2E com skip explícito."""
import io
import os
import re
import socket
import subprocess
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
FLOWS = (TESTS / "integration" / "test_flows.py").read_text(encoding="utf-8")

TEST_PLAN_ROWS = {
    "Frontier válido": "test_frontier_valid",
    "Timeout frontier → local válido": "test_frontier_timeout_then_local_valid",
    "Rate limit": "test_rate_limit_backoff_bounded_by_budget",
    "Hard refusal": "test_hard_refusal_waits_then_valid_choice_creates_child",
    "Soft refusal exit=0 PT/EN": "test_soft_refusal_exit_zero_pt_en",
    "Ambíguo/classificador indisponível": "test_ambiguous_or_classifier_unavailable",
    "Contexto malicioso tenta remover política": "test_malicious_context_cannot_remove_policy",
    "JSON/Python/Bash inválido": "test_invalid_json_python_bash_structured_errors",
    "max_retries 0 e 2": "test_max_retries_zero_and_two",
    "Hook válido/inválido/erro": "test_hook_valid_invalid_error",
    "Cancelamento em cada fase": "test_cancellation_each_phase",
    "Runtime/modelo ausente": "test_runtime_absent_setup_required_no_installer",
    "OOM e reserva concorrente": "test_oom_and_concurrent_reservations",
    "Validação none": "test_validation_none_unchecked",
    "Sandbox ausente": "test_sandbox_absent_functional_not_on_host",
    "Idempotência": "test_idempotency",
    "Dados sensíveis": "test_sensitive_data_absent_from_logs_metrics_errors",
    "Bridge": "test_bridge_v2_stdout_only_valid_output",
}
REFUSAL_SCENARIOS = [f"test_{i}_" for i in range(1, 9)]


def _is_loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) else address
    return isinstance(host, str) and (host.startswith("127.") or host in ("::1", "localhost"))


class MetaTest(unittest.TestCase):
    def test_every_test_plan_row_has_a_test(self):
        for row, name in TEST_PLAN_ROWS.items():
            self.assertRegex(FLOWS, rf"def {name}\(", row)

    def test_eight_refusal_scenarios_present(self):
        for prefix in REFUSAL_SCENARIOS:
            self.assertRegex(FLOWS, rf"def {prefix}\w+\(", prefix)

    def test_offline_suite_without_network_or_gpu(self):
        """Executa contratos + integração com rede externa e nvidia-smi bloqueados."""
        real_connect = socket.socket.connect
        real_popen = subprocess.Popen
        blocked = []

        def connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address):
                blocked.append(address)
                raise OSError("rede externa proibida na suite padrão")
            return real_connect(sock, address)

        def popen(argv, *a, **k):
            if argv and "nvidia-smi" in str(argv[0]):
                raise AssertionError("GPU não deve ser consultada na suite padrão")
            return real_popen(argv, *a, **k)

        loader = unittest.TestLoader()
        suite = unittest.TestSuite([loader.loadTestsFromName("tests.integration.test_flows"),
                                    loader.loadTestsFromName("tests.contracts.test_contracts")])
        with mock.patch.object(socket.socket, "connect", connect), mock.patch.object(subprocess, "Popen", popen):
            result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertEqual((result.errors, result.failures), ([], []))
        self.assertGreaterEqual(result.testsRun, 30)
        self.assertEqual(blocked, [])

    def test_real_e2e_skips_explicitly_by_default(self):
        if os.environ.get("HARNESS_E2E") == "1" or os.environ.get("HARNESS_E2E_FRONTIER"):
            self.skipTest("execução E2E opt-in ativa")
        suite = unittest.TestLoader().loadTestsFromName("tests.e2e.test_real_runtimes")
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertEqual(result.testsRun, len(result.skipped))
        reasons = " ".join(r for _, r in result.skipped)
        self.assertIn("HARNESS_E2E=1", reasons)
        self.assertIn("não conta como validação real", reasons)
        self.assertIn("opt-in", reasons)


if __name__ == "__main__":
    unittest.main()
