"""HWD-01: descoberta NVIDIA com fixtures (sem GPU)."""
import unittest

from harness.contracts.protocols import HardwareProvider, ManualClock
from harness.hardware.nvidia import NvidiaSmiProvider, parse_nvidia_smi

TWO_GPUS = ("0, GPU-aaaa, NVIDIA GeForce RTX 3060, 12288, 11000\n"
            "1, GPU-bbbb, NVIDIA GeForce RTX 3060, 12288, 3000\n")


class Fake:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, []

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.exc:
            raise self.exc
        return self.result


class NvidiaTest(unittest.TestCase):
    def provider(self, fake):
        return NvidiaSmiProvider(command=fake, clock=ManualClock(), timeout_s=3)

    def inv(self, fake):
        return self.provider(fake).inventory(refresh=True, deadline=ManualClock().monotonic() + 10)

    def test_multiple_gpus_per_device_no_sum(self):
        fake = Fake((0, TWO_GPUS, ""))
        inv = self.inv(fake)
        self.assertIsInstance(self.provider(fake), HardwareProvider)
        self.assertEqual([d.id for d in inv.devices], ["gpu:nvidia:GPU-aaaa", "gpu:nvidia:GPU-bbbb"])
        self.assertEqual([(d.free_mib, d.total_mib) for d in inv.devices], [(11000, 12288), (3000, 12288)])
        self.assertTrue(all(d.source == "nvidia-smi" and d.kind == "gpu" for d in inv.devices))
        self.assertIsNone(inv.unified_available_mib)
        self.assertIsNone(inv.ram_available_mib)
        self.assertNotIn(14000, [d.free_mib for d in inv.devices])
        argv, timeout = fake.calls[0]
        self.assertEqual(argv[0], "nvidia-smi")
        self.assertIn("--format=csv,noheader,nounits", argv)
        self.assertLessEqual(timeout, 3)

    def test_missing_tool_partial_inventory(self):
        inv = self.inv(Fake(exc=FileNotFoundError()))
        self.assertEqual(inv.devices, ())
        self.assertTrue(any("ausente" in w for w in inv.warnings))

    def test_malformed_output(self):
        out = "0, GPU-a, X, 8192, 8000\nlixo sem campos\n1, GPU-b, Y, abc, 1\n2, GPU-c, Z, [N/A], [N/A]\n3, GPU-d, W, 100, 200\n"
        devices, warnings = parse_nvidia_smi(out)
        self.assertEqual([d.id for d in devices], ["gpu:nvidia:GPU-a", "gpu:nvidia:GPU-c", "gpu:nvidia:GPU-d"])
        self.assertEqual((devices[1].free_mib, devices[1].total_mib), (None, None))
        self.assertIsNone(devices[2].free_mib)  # livre > total => desconhecido
        self.assertEqual(len(warnings), 3)

    def test_timeout_and_nonzero(self):
        inv = self.inv(Fake((None, "", "timeout")))
        self.assertEqual(inv.devices, ())
        self.assertTrue(any("timeout" in w for w in inv.warnings))
        inv = self.inv(Fake((9, "", "NVIDIA-SMI has failed")))
        self.assertTrue(any("código 9" in w for w in inv.warnings))

    def test_deadline_exhausted(self):
        clock = ManualClock()
        fake = Fake((0, TWO_GPUS, ""))
        inv = NvidiaSmiProvider(command=fake, clock=clock).inventory(refresh=True, deadline=clock.monotonic() - 1)
        self.assertEqual(fake.calls, [])
        self.assertEqual(inv.devices, ())
        self.assertEqual(inv.observed_at, clock.now())


if __name__ == "__main__":
    unittest.main()
