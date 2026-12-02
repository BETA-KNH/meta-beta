"""Unit tests for beta_netd (run: python3 -m unittest discover -s tests)."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent.parent / "meta-beta-core/recipes-networking/beta-netd/files/beta_netd.py"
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
        self.assertTrue(bn.local_allowed("10.42.0.1", "10.42.0.1"))
        self.assertTrue(bn.local_allowed("127.0.0.1", "10.42.0.1"))
        self.assertFalse(bn.local_allowed("10.42.0.55", "10.42.0.1"))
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
    cfg.data_salt_file = os.path.join(tempfile.mkdtemp(), "salt")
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
        cfg.data_salt_file = os.path.join(tempfile.mkdtemp(), "salt")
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


class HostAndOrigin(unittest.TestCase):
    NAMES = {"localhost", "beta-robot", "beta-robot.local"}

    def test_host_header(self):
        for ok in ("10.42.0.1", "10.42.0.1:80", "[::1]:80", "localhost:8080",
                   "beta-robot.local", "Beta-Robot.local.", "192.168.1.9"):
            self.assertTrue(bn.host_allowed(ok, self.NAMES), ok)
        for bad in ("", "evil.example.com", "evil.example.com:80",
                    "10.42.0.1.evil.com", "beta-robot.local.evil.com"):
            self.assertFalse(bn.host_allowed(bad, self.NAMES), bad)

    def test_origin(self):
        self.assertTrue(bn.origin_allowed(None, "10.42.0.1"))
        self.assertTrue(bn.origin_allowed("http://10.42.0.1", "10.42.0.1"))
        self.assertFalse(bn.origin_allowed("http://evil.example", "10.42.0.1"))
        self.assertFalse(bn.origin_allowed("null", "10.42.0.1"))


class Salt(unittest.TestCase):
    def test_private_salt_wins(self):
        with tempfile.TemporaryDirectory() as d:
            priv = Path(d) / "priv"
            priv.write_text("secret\n")
            self.assertEqual(bn.load_or_create_salt(str(priv), str(Path(d) / "data/salt")), "secret")
            self.assertFalse((Path(d) / "data").exists())

    def test_random_salt_is_generated_once_and_private(self):
        with tempfile.TemporaryDirectory() as d:
            data = str(Path(d) / "dir/salt")
            first = bn.load_or_create_salt(str(Path(d) / "missing"), data)
            self.assertGreaterEqual(len(first), 32)
            self.assertEqual(first, bn.load_or_create_salt(str(Path(d) / "missing"), data))
            self.assertEqual(oct(os.stat(data).st_mode & 0o777), "0o600")

    def test_salts_differ_between_devices_and_never_public(self):
        with tempfile.TemporaryDirectory() as d:
            a = bn.load_or_create_salt("/nonexistent", str(Path(d) / "a"))
            b = bn.load_or_create_salt("/nonexistent", str(Path(d) / "b"))
            self.assertNotEqual(a, b)
            self.assertNotIn("default", a)

    def test_unwritable_location_still_random(self):
        a = bn.load_or_create_salt("/nonexistent", "/proc/nope/salt")
        b = bn.load_or_create_salt("/nonexistent", "/proc/nope/salt")
        self.assertNotEqual(a, b)


class Http(unittest.TestCase):
    """Real HTTP round trips against the handler on an ephemeral loopback port."""

    def setUp(self):
        import http.client
        import threading
        self.http = http.client
        self.tmp = tempfile.mkdtemp()
        cfg = bn.Config(None)
        cfg.upload_dir = os.path.join(self.tmp, "up")
        cfg.data_salt_file = os.path.join(self.tmp, "salt")
        cfg.ui_file = os.path.join(self.tmp, "index.html")
        Path(cfg.ui_file).write_text("<html>ui</html>")
        with mock.patch.object(bn, "read_serial", return_value="abcd1234"):
            self.netd = bn.Netd(cfg)
        self.netd.status = mock.Mock(return_value={"hotspot": {}})
        self.netd.install_bundle_async = mock.Mock()
        self.netd.connect_async = mock.Mock(return_value=True)
        self.srv = bn.ThreadingHTTPServer(("127.0.0.1", 0), bn.make_handler(self.netd))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, method, path, body=None, headers=None, host=None):
        c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    GOOD = {"X-Beta-Request": "1", "Content-Type": "application/json"}

    def test_get_ui_and_status(self):
        self.assertEqual(self.req("GET", "/")[0], 200)
        self.assertEqual(self.req("GET", "/api/status")[0], 200)
        self.assertEqual(self.req("GET", "/nope")[0], 404)

    def test_dns_rebinding_host_rejected(self):
        self.assertEqual(self.req("GET", "/api/status", host="evil.example.com")[0], 403)
        st, _ = self.req("POST", "/api/connect", b'{"ssid":"x"}', self.GOOD, host="evil.example.com")
        self.assertEqual(st, 403)

    def test_post_requires_custom_header(self):
        st, _ = self.req("POST", "/api/connect", b'{"ssid":"x"}', {"Content-Type": "text/plain"})
        self.assertEqual(st, 403)
        self.netd.connect_async.assert_not_called()

    def test_post_rejects_cross_origin(self):
        h = dict(self.GOOD, Origin="http://evil.example")
        self.assertEqual(self.req("POST", "/api/connect", b'{"ssid":"x"}', h)[0], 403)

    def test_post_ok_same_origin(self):
        h = dict(self.GOOD, Origin=f"http://127.0.0.1:{self.port}")
        st, _ = self.req("POST", "/api/connect", b'{"ssid":"x"}', h)
        self.assertEqual(st, 202)
        self.netd.connect_async.assert_called_once()

    def test_negative_and_garbage_content_length(self):
        for value in ("-5", "abc"):
            st, _ = self.req("POST", "/api/connect", b"", dict(self.GOOD, **{"Content-Length": value}))
            self.assertEqual(st, 400, value)
        st, _ = self.req("POST", "/api/update", b"", dict(self.GOOD, **{"Content-Length": "-1"}))
        self.assertEqual(st, 400)

    def test_oversized_json_rejected(self):
        st, _ = self.req("POST", "/api/connect", b"x" * 9000, self.GOOD)
        self.assertEqual(st, 400)

    def test_bad_password_length(self):
        body = b'{"ssid":"x","password":"short"}'
        self.assertEqual(self.req("POST", "/api/connect", body, self.GOOD)[0], 400)

    def test_upload_unique_file_and_single_flight(self):
        st, _ = self.req("POST", "/api/update", b"bundle-bytes", self.GOOD)
        self.assertEqual(st, 202)
        path = self.netd.install_bundle_async.call_args[0][0]
        self.assertEqual(Path(path).read_bytes(), b"bundle-bytes")
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
        # install is "running" -> a second upload is refused
        self.netd.update = {"state": "running", "message": ""}
        self.assertEqual(self.req("POST", "/api/update", b"more", self.GOOD)[0], 409)

    def test_concurrent_upload_claims_slot_first(self):
        self.assertTrue(self.netd.begin_receive())
        self.assertFalse(self.netd.begin_receive())
        self.assertEqual(self.req("POST", "/api/update", b"x", self.GOOD)[0], 409)

    def test_upload_deadline(self):
        self.assertEqual(bn.upload_deadline(1024), 120)
        self.assertEqual(bn.upload_deadline(64 * 1024 * 1000), 1000)

    def test_unexpected_exception_releases_slot(self):
        with mock.patch.object(bn.shutil, "disk_usage", side_effect=RuntimeError("boom")):
            st, _ = self.req("POST", "/api/update", b"x", self.GOOD)
        self.assertEqual(st, 500)
        self.assertEqual(self.netd.update["state"], "error")
        self.assertTrue(self.netd.begin_receive())

    def test_slow_upload_times_out_and_releases_slot(self):
        with mock.patch.object(bn, "upload_deadline", return_value=-1):
            st, _ = self.req("POST", "/api/update", b"abc", self.GOOD)
        self.assertEqual(st, 408)
        self.assertTrue(self.netd.begin_receive())
        self.assertEqual(list(Path(self.netd.cfg.upload_dir).glob("upload-*")), [])

    def test_receiving_does_not_block_hotspot_policy(self):
        n = make_netd()
        n.boot = n.last_connected = 0
        n.update = {"state": "receiving", "message": ""}
        n.sta_connected = mock.Mock(return_value=False)
        n.ap_is_up = mock.Mock(return_value=False)
        with mock.patch.object(bn.time, "monotonic", return_value=9999):
            n.tick()
        n.bring_up_ap.assert_called_once()

    def test_failed_upload_releases_slot(self):
        self.netd.cfg.upload_dir = "/proc/denied/dir"
        st, _ = self.req("POST", "/api/update", b"x", self.GOOD)
        self.assertEqual(st, 500)
        self.assertEqual(self.netd.update["state"], "error")
        self.assertTrue(self.netd.begin_receive())


class HotspotPasswordTests(unittest.TestCase):
    def test_valid_psk(self):
        self.assertTrue(bn.valid_psk("beta-robot"))
        self.assertFalse(bn.valid_psk("short"))
        self.assertFalse(bn.valid_psk("x" * 64))
        self.assertFalse(bn.valid_psk("zażółć-gęślą"))

    def test_write_then_read_psk(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "hotspot-psk")
            bn.write_private(path, "new-secret-pw\n")
            self.assertEqual(bn.read_psk(path), "new-secret-pw")
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


class UniqueSsidTests(unittest.TestCase):
    def test_free(self):
        self.assertEqual(bn.unique_ssid("beta-robot", "10000000abcd1234", []), "beta-robot-1234")

    def test_collision_uses_more_serial(self):
        self.assertEqual(bn.unique_ssid("beta-robot", "10000000abcd1234", ["beta-robot-1234"]),
                         "beta-robot-D1234")

    def test_exhausted_appends_counter(self):
        taken = [f"beta-robot-{'AB'[-n:]}" for n in range(1, 3)] + ["beta-robot-AB", "beta-robot-AB-2"]
        self.assertEqual(bn.unique_ssid("beta-robot", "ab", taken), "beta-robot-AB-3")


class SystemInfoTests(unittest.TestCase):
    def test_release_and_slots(self):
        self.assertEqual(bn.parse_release("VERSION=0.1.0\nGIT=abc\njunk\n"),
                         {"VERSION": "0.1.0", "GIT": "abc"})
        data = {"slots": [{"rootfs.1": {"bootname": "B", "boot_status": "bad", "state": "inactive"}},
                          {"rootfs.0": {"bootname": "A", "boot_status": "good", "state": "booted"}},
                          {"data.0": {}}]}
        self.assertEqual([(x["name"], x["boot"]) for x in bn.parse_slots(data)],
                         [("A", "good"), ("B", "bad")])

    def test_system_info_tolerates_missing_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            info = bn.system_info(d)
            self.assertIsNone(info["version"])
            self.assertIsNone(info["temp_c"])
            self.assertFalse(info["verified"])

    def test_logs_are_capped_and_survive_failures(self):
        report = bn.collect_logs(lambda cmd, timeout=0: (1, "x" * bn.MAX_LOG, "boom"))
        self.assertLess(len(report), bn.MAX_LOG + 4096)
        self.assertIn("boom", report)


if __name__ == "__main__":
    unittest.main()
