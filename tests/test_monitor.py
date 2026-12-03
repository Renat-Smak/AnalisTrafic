import unittest

from detector.monitor import LocalMonitor, WARMUP


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.monitor = LocalMonitor()

    def sample(self, step, received, sent=0, extra=None):
        rows = {42: ("Ethernet", (received, sent, 0, 0)), **(extra or {})}
        self.monitor.sample(rows, 2 * step, "2026-01-01T10:00:00+03:00")
        return self.monitor.snapshot()

    def test_idle_warmup_then_spike_and_recovery(self):
        for step in range(WARMUP + 1):
            result = self.sample(step, 0)
            self.assertFalse(result["events"])
        self.assertTrue(result["adapters"][0]["limits"])
        result = self.sample(WARMUP + 1, 200000)
        signal = result["events"][0]
        self.assertEqual(signal["adapter"], "Ethernet")
        self.assertEqual(signal["value"], 100000)
        self.assertEqual(signal["limit"], 32768)
        self.assertTrue(result["adapters"][0]["alert"])
        result = self.sample(WARMUP + 2, 200000)
        self.assertFalse(result["adapters"][0]["alert"])
        self.assertEqual(len(result["events"]), 1)

    def test_profiles_are_independent_and_disconnection_discards_baseline(self):
        for step in range(WARMUP + 1):
            self.sample(step, step * 200000, extra={77: ("VPN", (0, 0, 0, 0))})
        result = self.sample(WARMUP + 1, (WARMUP + 1) * 200000, extra={77: ("VPN", (200000, 0, 0, 0))})
        self.assertEqual([e["adapter"] for e in result["events"]], ["VPN"])
        self.sample(WARMUP + 2, 0)
        result = self.sample(WARMUP + 3, 0, extra={77: ("VPN", (300000, 0, 0, 0))})
        self.assertIsNone(result["adapters"][0]["limits"])
        self.assertEqual(result["adapters"][1]["samples"], 0)

    def test_sleep_restarts_calibration_and_history_is_bounded(self):
        for step in range(WARMUP + 1):
            self.sample(step, 0)
        for i in range(1, 110):
            self.sample(WARMUP + i, 200000 * i)
        self.assertEqual(len(self.monitor.snapshot()["events"]), 100)
        result = self.sample(WARMUP + 150, 99999999)
        self.assertIsNone(result["adapters"][0]["rates"])
        self.assertEqual(result["adapters"][0]["samples"], 0)
