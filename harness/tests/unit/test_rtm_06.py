"""RTM-06: diagnóstico informativo sem instalação."""
import subprocess
import unittest
import urllib.request
from unittest import mock

from harness.contracts.config import ModelRequirements
from harness.contracts.errors import ErrorCode, ErrorInfo
from harness.contracts.protocols import ProvisioningAdvisor
from harness.contracts.result import ModelDescriptor
from harness.runtimes.provisioning import ProvisioningAdvisorImpl, diagnose
from harness.runtimes.registry import EndpointStatus, RegistrySnapshot

REQ = ModelRequirements(context_tokens=8192, capabilities=("json",))


def snap(models=(), endpoints=()):
    return RegistrySnapshot(tuple(models), tuple(endpoints), ())


class ProvisioningTest(unittest.TestCase):
    def setUp(self):
        self.guards = [mock.patch.object(subprocess, "Popen", side_effect=AssertionError("processo proibido")),
                       mock.patch.object(subprocess, "run", side_effect=AssertionError("processo proibido")),
                       mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("rede proibida"))]
        for g in self.guards:
            g.start()

    def tearDown(self):
        for g in self.guards:
            g.stop()

    def test_empty_registry(self):
        d = diagnose(snap(), REQ)
        self.assertEqual([f.code for f in d.findings], ["no_runtime_configured"])
        self.assertTrue(d.setup_required)
        self.assertIn("runtime_endpoints", d.suggestions[0])

    def test_runtime_without_model_and_offline(self):
        d = diagnose(snap(endpoints=[EndpointStatus("ollama", "local", True, 0),
                                     EndpointStatus("vllm", "gpu", False, 0, ErrorInfo.of(ErrorCode.UNAVAILABLE))]),
                     REQ)
        codes = {f.code for f in d.findings}
        self.assertEqual(codes, {"runtime_without_models", "runtime_unavailable"})
        text = " ".join(d.suggestions)
        self.assertIn("ollama pull <modelo>", text)
        self.assertIn("não baixa nem instala", text)

    def test_incompatible_model(self):
        m = ModelDescriptor("ollama", "local", "tiny", (), 2048, None, 1000)
        d = diagnose(snap([m], [EndpointStatus("ollama", "local", True, 1)]), REQ)
        self.assertIn("no_compatible_model", {f.code for f in d.findings})
        self.assertTrue(any("capacidades json" in s and "8192" in s for s in d.suggestions))
        ok = ModelDescriptor("ollama", "local", "good", ("json",), 32768, None, 5000)
        self.assertFalse(diagnose(snap([m, ok], [EndpointStatus("ollama", "local", True, 2)]), REQ).findings)

    def test_no_credentials_in_text(self):
        err = ErrorInfo.of(ErrorCode.AUTH_FAILED, "token=sk-secretcanary123456")
        m = ModelDescriptor("vllm", "http://user:pass@x", "m")
        d = diagnose(snap([m], [EndpointStatus("vllm", "e", False, 0, err)]), REQ, errors=[err])
        blob = repr(d)
        self.assertNotIn("sk-secretcanary", blob)
        self.assertNotIn("user:pass@", blob)

    def test_advisor_protocol_and_no_install_calls(self):
        class Reg:
            last_snapshot = snap(endpoints=[EndpointStatus("ollama", "local", True, 0)])
        adv = ProvisioningAdvisorImpl(Reg())
        self.assertIsInstance(adv, ProvisioningAdvisor)
        out = adv.suggestions([], REQ, [ErrorInfo.of(ErrorCode.RESOURCE_EXHAUSTED)])
        self.assertTrue(any("Libere memória" in s for s in out))
        self.assertEqual(ProvisioningAdvisorImpl().suggestions([], REQ, []), [])


if __name__ == "__main__":
    unittest.main()
