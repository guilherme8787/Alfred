"""HWD-04: tiers e composição de inventário."""
import unittest
from datetime import datetime, timezone

from harness.contracts.errors import ErrorCode, HarnessError, Tier
from harness.contracts.protocols import ManualClock
from harness.contracts.result import Device, HardwareInventory
from harness.hardware.discovery import CompositeHardwareProvider
from harness.models.tiers import resolve_tier, tier_for

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def inv(*devices):
    return HardwareInventory(tuple(devices), 8, None, None, NOW)


def gpu(i, free, total=None):
    return Device(f"gpu:{i}", "gpu", free, total if total is not None else max(free or 0, 1), "nvidia-smi")


class TierTest(unittest.TestCase):
    def test_boundaries(self):
        cases = [(11999, "gpu", Tier.TIER_1_8GB), (12000, "gpu", Tier.TIER_2_16GB),
                 (19999, "gpu", Tier.TIER_2_16GB), (20000, "gpu", Tier.TIER_3_24GB_PLUS),
                 (64000, "gpu", Tier.TIER_3_24GB_PLUS), (63999, "unified", Tier.TIER_3_24GB_PLUS),
                 (64000, "unified", Tier.TIER_4_UNIFIED_128GB)]
        for mib, kind, tier in cases:
            self.assertEqual(tier_for(mib, kind), tier, (mib, kind))
        r = resolve_tier(inv(gpu(0, 12000)))
        self.assertEqual((r.tier, r.device_id, r.basis), (Tier.TIER_2_16GB, "gpu:0", "gpu"))
        # margem reduz memória utilizável e cruza a fronteira
        self.assertEqual(resolve_tier(inv(gpu(0, 12500)), margin_mib=1000).tier, Tier.TIER_1_8GB)
        u = Device("unified:host", "unified", 64000, 131072, "sysctl+vm_stat")
        self.assertEqual(resolve_tier(inv(u)).tier, Tier.TIER_4_UNIFIED_128GB)
        self.assertEqual(resolve_tier(inv(u), margin_mib=1).tier, Tier.TIER_3_24GB_PLUS)

    def test_two_small_gpus_do_not_become_one_big(self):
        r = resolve_tier(inv(gpu(0, 10000), gpu(1, 10000)))
        self.assertEqual(r.tier, Tier.TIER_1_8GB)
        self.assertEqual(r.usable_mib, 10000)
        r = resolve_tier(inv(gpu(0, 8000), gpu(1, 21000)))
        self.assertEqual((r.tier, r.device_id), (Tier.TIER_3_24GB_PLUS, "gpu:1"))

    def test_cpu_fallback(self):
        cpu = Device("cpu:host", "cpu", 30000, 32000, "procfs")
        r = resolve_tier(inv(cpu))
        self.assertEqual((r.tier, r.basis, r.device_id), (Tier.TIER_1_8GB, "cpu", "cpu:host"))
        self.assertTrue(any("não garante" in w for w in r.warnings))
        r = resolve_tier(inv(cpu), allow_cpu=False)
        self.assertEqual((r.basis, r.device_id), ("none", None))
        r = resolve_tier(inv(gpu(0, None, 8192)))
        self.assertEqual(r.basis, "none")

    def test_manual_override(self):
        with self.assertRaises(HarnessError) as cm:
            resolve_tier(inv(gpu(0, 8000)), requested=Tier.TIER_3_24GB_PLUS)
        self.assertEqual(cm.exception.info.code, ErrorCode.CAPABILITY_MISMATCH)
        with self.assertRaises(HarnessError):
            resolve_tier(inv(gpu(0, 30000)), requested=Tier.TIER_4_UNIFIED_128GB)  # GPU não é unified
        r = resolve_tier(inv(gpu(0, 30000)), requested=Tier.TIER_2_16GB)
        self.assertEqual((r.tier, r.device_id), (Tier.TIER_2_16GB, "gpu:0"))


class _P:
    def __init__(self, inventory=None, exc=None):
        self.inv, self.exc = inventory, exc

    def inventory(self, *, refresh, deadline):
        if self.exc:
            raise self.exc
        return self.inv


class DiscoveryTest(unittest.TestCase):
    def test_merge_without_double_counting(self):
        clock = ManualClock()
        nvidia = _P(HardwareInventory((gpu(0, 8000),), None, None, None, NOW, ("w-gpu",)))
        cpu = _P(HardwareInventory((Device("cpu:host", "cpu", 20000, 32000, "procfs"),), 8, 20000, None, NOW))
        broken = _P(exc=RuntimeError("x"))
        merged = CompositeHardwareProvider([nvidia, broken, cpu], clock).inventory(refresh=True, deadline=1e9)
        self.assertEqual([d.id for d in merged.devices], ["gpu:0", "cpu:host"])
        self.assertEqual((merged.cpu_count, merged.ram_available_mib), (8, 20000))
        self.assertIn("w-gpu", merged.warnings)
        self.assertTrue(any("falha RuntimeError" in w for w in merged.warnings))

    def test_unified_pool_not_counted_twice(self):
        unified = _P(HardwareInventory((Device("unified:host", "unified", 50000, 65536, "sysctl+vm_stat"),),
                                       None, None, 50000, NOW))
        cpu = _P(HardwareInventory((Device("cpu:host", "cpu", 50000, 65536, "vm_stat"),), 10, 50000, None, NOW))
        merged = CompositeHardwareProvider([unified, cpu], ManualClock()).inventory(refresh=True, deadline=1e9)
        self.assertIsNone(merged.ram_available_mib)
        self.assertEqual(merged.unified_available_mib, 50000)
        cpu_dev = merged.device("cpu:host")
        self.assertEqual((cpu_dev.free_mib, cpu_dev.total_mib), (None, None))
        self.assertEqual(sum(d.free_mib or 0 for d in merged.devices), 50000)


if __name__ == "__main__":
    unittest.main()
