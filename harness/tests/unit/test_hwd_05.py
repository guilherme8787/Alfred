"""HWD-05: cache de inventário com TTL, single-flight e falha segura."""
import threading
import time
import unittest

from harness.contracts.protocols import HardwareProvider, ManualClock
from harness.contracts.result import Device, HardwareInventory
from harness.hardware.cache import STALE_WARNING, CachedHardwareProvider


class Inner:
    def __init__(self, clock, gate=None):
        self.clock, self.gate, self.calls, self.fail = clock, gate, 0, False
        self.free = 8000
        self.lock = threading.Lock()

    def inventory(self, *, refresh, deadline):
        with self.lock:
            self.calls += 1
        if self.gate:
            self.gate.wait(5)
        if self.fail:
            raise RuntimeError("nvidia-smi travou")
        return HardwareInventory((Device("gpu:0", "gpu", self.free, 12000, "nvidia-smi"),), 4, 1000, None,
                                 self.clock.now())


class CacheTest(unittest.TestCase):
    def test_ttl_with_fake_clock(self):
        clock = ManualClock()
        inner = Inner(clock)
        cache = CachedHardwareProvider(inner, ttl_s=30, clock=clock)
        self.assertIsInstance(cache, HardwareProvider)
        a = cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        clock.advance(29.9)
        inner.free = 1000
        b = cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        self.assertIs(a, b)
        self.assertEqual(inner.calls, 1)
        clock.advance(0.2)  # passou do TTL
        c = cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        self.assertEqual(c.devices[0].free_mib, 1000)
        self.assertEqual(inner.calls, 2)

    def test_forced_refresh_and_invalidate(self):
        clock = ManualClock()
        inner = Inner(clock)
        cache = CachedHardwareProvider(inner, ttl_s=30, clock=clock)
        cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        cache.inventory(refresh=True, deadline=clock.monotonic() + 5)  # antes da reserva
        self.assertEqual(inner.calls, 2)
        cache.invalidate()
        cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        self.assertEqual(inner.calls, 3)

    def test_concurrent_refresh_single_flight(self):
        clock = ManualClock()
        gate = threading.Event()
        inner = Inner(clock, gate)
        cache = CachedHardwareProvider(inner, ttl_s=30, clock=clock)
        results = []
        threads = [threading.Thread(target=lambda: results.append(
            cache.inventory(refresh=True, deadline=clock.monotonic() + 100))) for _ in range(6)]
        for t in threads:
            t.start()
        time.sleep(0.1)
        gate.set()
        for t in threads:
            t.join(5)
        self.assertEqual(inner.calls, 1)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(r is results[0] for r in results))
        self.assertTrue(all(r.devices for r in results))  # nada parcial publicado

    def test_failure_after_snapshot_not_free_now(self):
        clock = ManualClock()
        inner = Inner(clock)
        cache = CachedHardwareProvider(inner, ttl_s=10, clock=clock)
        good = cache.inventory(refresh=False, deadline=clock.monotonic() + 5)
        self.assertEqual(good.devices[0].free_mib, 8000)
        inner.fail = True
        stale = cache.inventory(refresh=True, deadline=clock.monotonic() + 5)
        self.assertIsNone(stale.devices[0].free_mib)
        self.assertEqual(stale.devices[0].total_mib, 12000)
        self.assertIsNone(stale.ram_available_mib)
        self.assertIn(STALE_WARNING, stale.warnings)
        # o snapshot bom não foi substituído por dado parcial e não é servido como atual após falha forçada
        clock.advance(1)
        self.assertEqual(cache.inventory(refresh=False, deadline=clock.monotonic() + 5).devices[0].free_mib, 8000)

    def test_failure_without_snapshot(self):
        clock = ManualClock()
        inner = Inner(clock)
        inner.fail = True
        inv = CachedHardwareProvider(inner, clock=clock).inventory(refresh=False, deadline=clock.monotonic() + 1)
        self.assertEqual(inv.devices, ())
        self.assertIn(STALE_WARNING, inv.warnings)


if __name__ == "__main__":
    unittest.main()
