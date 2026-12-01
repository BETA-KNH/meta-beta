"""Unit tests for beta_netd (run: python3 -m unittest discover -s tests)."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent.parent / "recipes-networking/beta-netd/files/beta_netd.py"
spec = importlib.util.spec_from_file_location("beta_netd", SRC)
bn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bn)


class Terse(unittest.TestCase):
    def test_split_plain(self):
        self.assertEqual(bn.split_terse("a:b:c"), ["a", "b", "c"])

    def test_split_escaped_colon_and_backslash(self):
        self.assertEqual(bn.split_terse(r"My\:Net:70:WPA2"), ["My:Net", "70", "WPA2"])
        self.assertEqual(bn.split_terse(r"a\\b:c"), ["a\\b", "c"])

    def test_empty_trailing_field(self):
        self.assertEqual(bn.split_terse("wlan0:connected:"), ["wlan0", "connected", ""])


class Scan(unittest.TestCase):
    OUT = "Home:80:WPA2\nHome:55:WPA2\nCafe\\:Guest:40:--\n:30:WPA2\nWeak:x:WPA3\n\n"

    def test_dedupe_sort_and_open(self):
        nets = bn.parse_scan(self.OUT)
        self.assertEqual([n["ssid"] for n in nets], ["Home", "Cafe:Guest", "Weak"])
        self.assertEqual(nets[0]["signal"], 80)
        self.assertEqual(nets[1]["security"], "open")

    def test_key_mgmt(self):
        self.assertIsNone(bn.key_mgmt_for("open"))
        self.assertIsNone(bn.key_mgmt_for(""))
        self.assertEqual(bn.key_mgmt_for("WPA2"), "wpa-psk")
        self.assertEqual(bn.key_mgmt_for("WPA2 WPA3"), "wpa-psk")
        self.assertEqual(bn.key_mgmt_for("WPA3"), "sae")


class Devices(unittest.TestCase):
    def test_status(self):
        out = "wlan0:connected:Home\nuap0:unavailable:\neth0:unmanaged:\n"
        d = bn.parse_device_status(out)
        self.assertEqual(d["wlan0"], {"state": "connected", "connection": "Home"})
        self.assertEqual(d["uap0"]["connection"], "")

    def test_stations(self):
        dump = "Station aa:bb (on uap0)\n\tinactive time: 1 ms\nStation cc:dd (on uap0)\n"
        self.assertEqual(bn.count_stations(dump), 2)
        self.assertEqual(bn.count_stations(""), 0)


class Credentials(unittest.TestCase):
    def test_deterministic_and_valid(self):
        a = bn.ap_credentials("10000000abcd1234", "salt")
        self.assertEqual(a, bn.ap_credentials("10000000abcd1234", "salt"))
        ssid, pw = a
        self.assertEqual(ssid, "beta-robot-1234")
        self.assertTrue(8 <= len(pw) <= 63)
        self.assertRegex(pw, r"^[a-z2-7]{12}$")

    def test_unique_per_serial_and_salt(self):
        base = bn.ap_credentials("aaaa0001", "salt")[1]
        self.assertNotEqual(base, bn.ap_credentials("aaaa0002", "salt")[1])
        self.assertNotEqual(base, bn.ap_credentials("aaaa0001", "other")[1])

    def test_short_or_odd_serial(self):
        self.assertEqual(bn.ap_credentials("", "s")[0], "beta-robot-0000")
        self.assertEqual(bn.ap_credentials("ab", "s")[0], "beta-robot-AB")


class Access(unittest.TestCase):
    def test_hotspot_subnet_only_by_default(self):
        sub = "10.42.0.1/24"
        self.assertTrue(bn.client_allowed("10.42.0.17", sub))
        self.assertTrue(bn.client_allowed("127.0.0.1", sub))
        self.assertFalse(bn.client_allowed("192.168.1.5", sub))
        self.assertFalse(bn.client_allowed("not-an-ip", sub))
        self.assertTrue(bn.client_allowed("192.168.1.5", sub, allow_lan=True))


class Bundle(unittest.TestCase):
    def test_find_newest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(bn.find_bundle(d))
            os.mkdir(Path(d) / "beta-update")
            (Path(d) / "a-1.raucb").touch()
            (Path(d) / "beta-update" / "b-2.raucb").touch()
            (Path(d) / "notes.txt").touch()
            self.assertEqual(bn.find_bundle(d).name, "b-2.raucb")


def make_netd(mode="apsta", **over):
    cfg = bn.Config(None)
    cfg.mode = mode
    cfg.grace_s, cfg.lost_s, cfg.idle_off_s, cfg.retry_s = 60, 30, 300, 180
    for k, v in over.items():
        setattr(cfg, k, v)
    with mock.patch.object(bn, "read_serial", return_value="abcd1234"):
        n = bn.Netd(cfg)
    n.take_request = mock.Mock(return_value=False)
    n.bring_up_ap = mock.Mock(return_value=True)
    n.tear_down_ap = mock.Mock()
    n._retry_sta = mock.Mock()
    return n


class Policy(unittest.TestCase):
    def tick_at(self, n, t, connected, ap, clients=0):
        n.sta_connected = mock.Mock(return_value=connected)
        n.ap_is_up = mock.Mock(return_value=ap)
        n.ap_clients = mock.Mock(return_value=clients)
        with mock.patch.object(bn.time, "monotonic", return_value=t):
            n.tick()

    def test_grace_period_then_hotspot(self):
        n = make_netd()
        n.boot = n.last_connected = 1000
        self.tick_at(n, 1030, connected=False, ap=False)
        n.bring_up_ap.assert_not_called()
        self.tick_at(n, 1061, connected=False, ap=False)
        n.bring_up_ap.assert_called_once()

    def test_no_hotspot_when_connected(self):
        n = make_netd()
        n.boot = n.last_connected = 1000
        self.tick_at(n, 5000, connected=True, ap=False)
        n.bring_up_ap.assert_not_called()

    def test_hotspot_on_request_when_connected(self):
        n = make_netd()
        n.boot = n.last_connected = 1000
        n.take_request.return_value = True
        self.tick_at(n, 5000, connected=True, ap=False)
        n.bring_up_ap.assert_called_once()

    def test_idle_shutdown_only_without_clients(self):
        n = make_netd()
        n.boot = n.last_connected = 1000
        n.last_client = 5000
        self.tick_at(n, 5200, connected=True, ap=True, clients=0)
        n.tear_down_ap.assert_not_called()
        self.tick_at(n, 5301, connected=True, ap=True, clients=0)
        n.tear_down_ap.assert_called_once()

    def test_client_resets_idle_timer(self):
        n = make_netd()
        n.boot = n.last_connected = 1000
        n.last_client = 5000
        self.tick_at(n, 5290, connected=True, ap=True, clients=1)
        self.assertEqual(n.last_client, 5290)
        self.tick_at(n, 5500, connected=True, ap=True, clients=0)
        n.tear_down_ap.assert_not_called()

    def test_fallback_retries_known_networks_when_empty(self):
        n = make_netd("fallback")
        n.boot = n.last_connected = 0
        n.ap_since = 1000
        self.tick_at(n, 1100, connected=False, ap=True, clients=0)
        n._retry_sta.assert_not_called()
        self.tick_at(n, 1200, connected=False, ap=True, clients=0)
        n._retry_sta.assert_called_once()

    def test_fallback_does_not_retry_with_client(self):
        n = make_netd("fallback")
        n.boot = n.last_connected = 0
        n.ap_since = 1000
        self.tick_at(n, 2000, connected=False, ap=True, clients=1)
        n._retry_sta.assert_not_called()

    def test_apsta_never_drops_hotspot_to_retry(self):
        n = make_netd("apsta")
        n.boot = n.last_connected = 0
        n.ap_since = 1000
        self.tick_at(n, 5000, connected=False, ap=True, clients=0)
        n._retry_sta.assert_not_called()

    def test_busy_job_blocks_policy(self):
        n = make_netd()
        n.boot = n.last_connected = 0
        n.job = {"state": "running", "message": ""}
        self.tick_at(n, 9999, connected=False, ap=False)
        n.bring_up_ap.assert_not_called()


class Degrade(unittest.TestCase):
    def test_apsta_failure_degrades_to_fallback(self):
        cfg = bn.Config(None)
        with mock.patch.object(bn, "read_serial", return_value="abcd1234"):
            n = bn.Netd(cfg)
        calls = []

        def fake_run(cmd, timeout=30):
            calls.append(cmd)
            if cmd[:3] == ["iw", "dev", cfg.sta_iface] and "add" in cmd:
                return 1, "", "not supported"
            if cmd[:2] == ["ip", "link"]:
                return 1, "", ""
            return 0, "", ""

        n.sta_connected = mock.Mock(return_value=False)
        with mock.patch.object(bn, "run", side_effect=fake_run):
            self.assertTrue(n.bring_up_ap())
        self.assertEqual(n.mode, "fallback")
        up = [c for c in calls if c[:3] == ["nmcli", "connection", "up"]]
        self.assertEqual(up[-1][-1], cfg.sta_iface)


class ConfigFile(unittest.TestCase):
    def test_overrides(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as f:
            f.write("[netd]\nmode = fallback\ncountry = DE\nidle_off_s = 60\nallow_lan = yes\n")
        try:
            cfg = bn.Config(f.name)
            self.assertEqual((cfg.mode, cfg.country, cfg.idle_off_s, cfg.allow_lan),
                             ("fallback", "DE", 60.0, True))
            self.assertEqual(cfg.http_port, 80)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
