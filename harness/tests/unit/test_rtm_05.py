"""RTM-05: seleção por recursos/capacidades e reservas."""
import threading
import unittest
from datetime import datetime, timezone

from harness.contracts.config import HarnessConfig, ModelRequirements, ResourcePolicy
from harness.contracts.errors import ErrorCode, HarnessError, Tier
from harness.contracts.protocols import CancelToken, ManualClock, ModelSelector
from harness.contracts.result import Device, HardwareInventory, ModelDescriptor
from harness.models.reservations import ReservationManager
from harness.models.resolver import ResourceModelSelector, estimate_footprint

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
POLICY = ResourcePolicy(memory_margin_mib=500, kv_cache_mib_per_1k_tokens=100, allow_cpu=False)


def cfg(**req):
    return HarnessConfig(model_requirements=ModelRequirements(**req), resources=POLICY)


def inv(*devs):
    return HardwareInventory(tuple(devs), 8, None, None, NOW)


GPU = Device("gpu:0", "gpu", 10000, 12000, "nvidia-smi")
M = ModelDescriptor("ollama", "local", "m7b", ("json",), 8192, "q4", 5000)


class SelectorTest(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()
        self.sel = ResourceModelSelector(ReservationManager(self.clock, ttl_s=60), self.clock)

    def test_footprint_uses_context_kv_and_margin_not_disk(self):
        self.assertEqual(estimate_footprint(M, ModelRequirements(context_tokens=4000), POLICY), 5000 + 400 + 500)
        self.assertIsNone(estimate_footprint(ModelDescriptor("o", "e", "x"), ModelRequirements(), POLICY))
        self.assertEqual(estimate_footprint(ModelDescriptor("o", "e", "x"), ModelRequirements(
            estimated_memory_mib=3000, context_tokens=1000), POLICY), 3600)

    def test_two_concurrent_selections_do_not_exceed_capacity(self):
        self.assertIsInstance(self.sel, ModelSelector)
        results, errors = [], []
        barrier = threading.Barrier(2)

        def worker():
            barrier.wait()
            try:
                results.append(self.sel.reserve([M], inv(GPU), cfg(context_tokens=4000)))
            except HarnessError as exc:
                errors.append(exc.info.code)
        ts = [threading.Thread(target=worker) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(results), 1)  # 5900*2 > 10000
        self.assertEqual(errors, [ErrorCode.RESOURCE_EXHAUSTED])
        self.assertLessEqual(self.sel.reservations.reserved_on("gpu:0"), 10000)
        self.sel.release(results[0].reservation_id)
        self.assertEqual(self.sel.reservations.reserved_on("gpu:0"), 0)

    def test_cancellation_releases_reservation(self):
        tok = CancelToken()
        with self.assertRaises(HarnessError):
            with self.sel.reservation([M], inv(GPU), cfg()) as s:
                self.assertEqual(len(self.sel.reservations.active()), 1)
                tok.cancel()
                tok.raise_if_cancelled()
        self.assertEqual(self.sel.reservations.active(), [])
        self.sel.release(s.reservation_id)  # idempotente

    def test_unknown_model_requires_configured_estimate(self):
        unknown = ModelDescriptor("ollama", "local", "mystery", ("json",), 8192)
        with self.assertRaises(HarnessError) as cm:
            self.sel.reserve([unknown], inv(GPU), cfg())
        self.assertEqual(cm.exception.info.code, ErrorCode.SETUP_REQUIRED)
        s = self.sel.reserve([unknown], inv(GPU), cfg(estimated_memory_mib=4000))
        self.assertEqual(s.model.model_id, "mystery")

    def test_capabilities_context_quantization_filters(self):
        for req in (dict(capabilities=("vision",)), dict(context_tokens=16000), dict(quantization="q8")):
            with self.assertRaises(HarnessError) as cm:
                self.sel.reserve([M], inv(GPU), cfg(**req))
            self.assertEqual(cm.exception.info.code, ErrorCode.SETUP_REQUIRED, req)
        s = self.sel.reserve([M], inv(GPU), cfg(capabilities=("json",), quantization="Q4"))
        self.assertEqual((s.device_id, s.tier), ("gpu:0", Tier.TIER_1_8GB))

    def test_oom_not_repeated_without_change(self):
        s = self.sel.reserve([M], inv(GPU), cfg())
        self.sel.release(s.reservation_id)
        self.sel.report_oom(s, inv(GPU))
        with self.assertRaises(HarnessError) as cm:
            self.sel.reserve([M], inv(GPU), cfg())
        self.assertEqual(cm.exception.info.code, ErrorCode.RESOURCE_EXHAUSTED)
        self.assertTrue(any("OOM anterior" in r.reason for r in self.sel.last_rejections))
        more = Device("gpu:0", "gpu", 11500, 12000, "nvidia-smi")
        self.assertEqual(self.sel.reserve([M], inv(more), cfg()).device_id, "gpu:0")

    def test_revalidates_free_memory_and_prefers_gpu(self):
        small = Device("gpu:0", "gpu", 4000, 12000, "nvidia-smi")
        big = Device("gpu:1", "gpu", 9000, 12000, "nvidia-smi")
        cpu = Device("cpu:host", "cpu", 64000, 64000, "procfs")
        self.assertEqual(self.sel.reserve([M], inv(small, big), cfg()).device_id, "gpu:1")
        with self.assertRaises(HarnessError):  # 4000+... não cabe; CPU não permitida
            self.sel.reserve([M], inv(small, cpu), cfg())
        allow = HarnessConfig(resources=ResourcePolicy(allow_cpu=True))
        self.assertEqual(self.sel.reserve([M], inv(small, cpu), allow).device_id, "cpu:host")
        unknown_free = Device("gpu:2", "gpu", None, 24000, "nvidia-smi")
        with self.assertRaises(HarnessError):
            self.sel.reserve([M], inv(unknown_free), cfg())

    def test_ttl_expiry_and_manual_tier_override(self):
        s = self.sel.reserve([M], inv(GPU), cfg())
        self.clock.advance(61)
        self.assertEqual(self.sel.reservations.reserved_on("gpu:0"), 0)
        self.assertGreater(s.expires_at, NOW)
        with self.assertRaises(HarnessError) as cm:
            self.sel.reserve([M], inv(GPU), HarnessConfig(tier=Tier.TIER_3_24GB_PLUS, resources=POLICY))
        self.assertEqual(cm.exception.info.code, ErrorCode.CAPABILITY_MISMATCH)


if __name__ == "__main__":
    unittest.main()
