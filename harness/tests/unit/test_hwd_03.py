"""HWD-03: memória unificada com fixtures."""
import unittest

from harness.contracts.protocols import HardwareProvider, ManualClock
from harness.hardware.unified import UnifiedMemoryProvider

VM = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 1048576.\n"
      "Pages inactive: 1048576.\nPages speculative: 0.\nPages active: 100.\n")


def cmd_factory(arm="1", memsize=str(128 * 1024 ** 3), vm=VM):
    calls = []

    def cmd(argv, timeout):
        calls.append(argv)
        if argv[-1] == "hw.optional.arm64":
            return (0, arm, "") if arm is not None else (1, "", "unknown oid")
        if argv[-1] == "hw.memsize":
            return (0, memsize, "") if memsize is not None else (1, "", "")
        if argv[0] == "vm_stat":
            return (0, vm, "") if vm is not None else (1, "", "")
        raise AssertionError(argv)
    cmd.calls = calls
    return cmd


def inv(platform, cmd):
    return UnifiedMemoryProvider(platform=platform, command=cmd, clock=ManualClock()).inventory(
        refresh=True, deadline=1e12)


class UnifiedTest(unittest.TestCase):
    def test_unified_fixture(self):
        p = UnifiedMemoryProvider(platform="darwin", command=cmd_factory(), clock=ManualClock())
        self.assertIsInstance(p, HardwareProvider)
        i = inv("darwin", cmd_factory())
        self.assertEqual(len(i.devices), 1)
        d = i.devices[0]
        self.assertEqual((d.kind, d.total_mib, d.free_mib), ("unified", 131072, 32768))
        self.assertEqual(i.unified_available_mib, 32768)
        self.assertIsNone(i.ram_available_mib)  # não contar RAM duas vezes

    def test_dedicated_or_intel_mac_is_unsupported(self):
        i = inv("darwin", cmd_factory(arm="0"))
        self.assertEqual(i.devices, ())
        self.assertIsNone(i.unified_available_mib)
        i = inv("linux", cmd_factory())
        self.assertEqual(i.devices, ())
        self.assertTrue(any("unsupported" in w for w in i.warnings))

    def test_missing_data_does_not_announce_128gb(self):
        i = inv("darwin", cmd_factory(vm=None))
        self.assertIsNone(i.devices[0].free_mib)
        self.assertIsNone(i.unified_available_mib)
        self.assertEqual(i.devices[0].total_mib, 131072)  # capacidade não é disponibilidade
        i = inv("darwin", cmd_factory(memsize=None, vm=None))
        self.assertEqual((i.devices[0].free_mib, i.devices[0].total_mib), (None, None))
        i = inv("darwin", cmd_factory(arm=None))
        self.assertEqual(i.devices, ())

    def test_missing_sysctl_binary(self):
        def cmd(argv, timeout):
            raise FileNotFoundError
        self.assertEqual(inv("darwin", cmd).devices, ())


if __name__ == "__main__":
    unittest.main()
