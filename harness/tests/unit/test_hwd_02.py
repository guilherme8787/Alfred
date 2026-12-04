"""HWD-02: CPU/RAM com fixtures por plataforma."""
import unittest

from harness.contracts.protocols import HardwareProvider, ManualClock
from harness.hardware.cpu import CpuRamProvider, parse_meminfo, parse_vm_stat

MEMINFO = """MemTotal:       32768000 kB
MemFree:         1024000 kB
MemAvailable:   20480000 kB
Buffers:          100000 kB
"""


def provider(platform="linux", text=MEMINFO, exc=None, cpus=8, command=None):
    def reader(path):
        if exc:
            raise exc
        assert path == "/proc/meminfo"
        return text
    return CpuRamProvider(platform=platform, read_text=reader, cpu_count=lambda: cpus, command=command,
                          clock=ManualClock())


def inv(p):
    return p.inventory(refresh=True, deadline=1e12)


class CpuRamTest(unittest.TestCase):
    def test_linux_fixture_available_not_total_nor_free(self):
        p = provider()
        self.assertIsInstance(p, HardwareProvider)
        i = inv(p)
        self.assertEqual(i.ram_available_mib, 20000)
        self.assertNotEqual(i.ram_available_mib, 32000)  # total
        self.assertNotEqual(i.ram_available_mib, 1000)   # MemFree
        self.assertEqual(i.cpu_count, 8)
        dev = i.devices[0]
        self.assertEqual((dev.kind, dev.free_mib, dev.total_mib, dev.source), ("cpu", 20000, 32000, "procfs"))
        self.assertEqual(i.warnings, ())

    def test_missing_memavailable_is_null(self):
        i = inv(provider(text="MemTotal: 1000 kB\nMemFree: 500 kB\n"))
        self.assertIsNone(i.ram_available_mib)
        self.assertTrue(i.warnings)

    def test_unknown_platform(self):
        i = inv(provider(platform="plan9", cpus=None))
        self.assertIsNone(i.ram_available_mib)
        self.assertIsNone(i.cpu_count)
        self.assertIsNone(i.devices[0].free_mib)
        self.assertEqual(len(i.warnings), 2)

    def test_permission_denied(self):
        i = inv(provider(exc=PermissionError()))
        self.assertIsNone(i.ram_available_mib)
        self.assertTrue(any("permissão" in w for w in i.warnings))

    def test_darwin_vm_stat(self):
        vm = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 65536.\n"
              "Pages inactive: 65536.\nPages speculative: 0.\nPages active: 999999.\n")
        self.assertEqual(parse_vm_stat(vm), 2048)

        def cmd(argv, timeout):
            return (0, vm, "") if argv[0] == "vm_stat" else (0, str(16 * 1024 ** 3), "")
        i = inv(provider(platform="darwin", command=cmd))
        self.assertEqual((i.ram_available_mib, i.devices[0].total_mib), (2048, 16384))

    def test_parse_meminfo(self):
        self.assertEqual(parse_meminfo(MEMINFO), (20000, 32000))
        self.assertEqual(parse_meminfo(""), (None, None))


if __name__ == "__main__":
    unittest.main()
