import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "beta_health", ROOT / "meta-beta-core/recipes-core/beta-health/files/beta_health.py")
bh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bh)


class Clock:
    def __init__(self):
        self.t = 0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class HealthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.reboots = 0

    def gate(self, ok):
        c = Clock()
        return bh.evaluate({"x": lambda: ok}, verified=os.path.join(self.d, "root/verified"),
                           state=os.path.join(self.d, "data/f.json"),
                           disable=os.path.join(self.d, "disable"), key="img",
                           reboot=self.reboot, clock=c, sleep=c.sleep)

    def reboot(self):
        self.reboots += 1

    def test_healthy_marks_verified_and_stays_trusted(self):
        self.assertEqual(self.gate(True), 0)
        self.assertEqual(self.gate(False), 0)        # verified image is never rolled back
        self.assertEqual(self.reboots, 0)

    def test_unhealthy_reboots_then_stops_looping(self):
        results = [self.gate(False) for _ in range(bh.MAX_REBOOTS + 3)]
        self.assertEqual(set(results), {1})
        self.assertEqual(self.reboots, bh.MAX_REBOOTS)

    def test_trusted_slot_resets_counter(self):
        self.gate(False)
        Path(self.d, "root").mkdir()
        Path(self.d, "root/verified").touch()
        self.gate(False)
        self.assertFalse(Path(self.d, "data/f.json").exists())

    def test_disable_file(self):
        Path(self.d, "disable").touch()
        self.assertEqual(self.gate(False), 0)

    def test_flapping_probe_fails_settle(self):
        seq = iter([True, False] * 100)
        c = Clock()
        self.assertEqual(bh.wait_healthy({"f": lambda: next(seq)}, clock=c, sleep=c.sleep), ["f"])

    def test_probes_parse_commands(self):
        self.assertTrue(bh.wifi_present(runner=lambda c, timeout=15: (0, "wlan0:wifi\nlo:loopback\n")))
        self.assertFalse(bh.wifi_present(runner=lambda c, timeout=15: (0, "eth0:ethernet\n")))
        self.assertTrue(bh.panel_answers(runner=lambda c, timeout=15: (0, "200\n")))


if __name__ == "__main__":
    unittest.main()
