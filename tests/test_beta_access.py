"""Unit tests for beta_access and tools/beta-credentials."""
import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name, path):
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


ba = load("beta_access", ROOT / "meta-beta-core/recipes-core/beta-access/files/beta_access.py")
bn = load("beta_netd", ROOT / "meta-beta-core/recipes-networking/beta-netd/files/beta_netd.py")
creds = load("beta_credentials", ROOT / "tools/beta-credentials")

# throw-away public keys (private halves discarded)
KA = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJMRgKlVf4myd+uF6ERnMJ/nGQPmLFM5BoK4685ehX2d a@test"
KB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJWJZgKeDR0QWumYQ9BbSD0I4HW6YrBNZ0AjXIfPo3rj b@test"
KC = ("ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEtLuKaq9KgV5rTcaz"
      "DmQ8ppbjAgGgwR6p/+6jAV2A4nJBNX+NcCngJC/x0O/NFWPholnrMDd4hBLyLTJa7uCxw= c@test")


def blob(line):
    return line.split()[1]


class Keys(unittest.TestCase):
    def test_key_blob(self):
        self.assertEqual(ba.key_blob(KA), blob(KA))
        self.assertEqual(ba.key_blob(KC), blob(KC))
        self.assertEqual(ba.key_blob('from="10.42.0.0/24",no-pty ' + KB), blob(KB))
        for bad in ("", "# " + KA, "ssh-ed25519", "ssh-ed25519 not-base64!",
                    "ssh-rsa " + blob(KA),          # blob names another type
                    "ssh-ed25519 QUJD",             # too short
                    "$6$salt$hash", "PermitRootLogin yes"):
            self.assertIsNone(ba.key_blob(bad), bad)

    def test_key_lines_dedupes_and_drops_junk(self):
        text = f"# team\n{KA}\n\n{KA} other comment\njunk line\n{KB}\n"
        self.assertEqual(ba.key_lines(text), [KA, KB])


class Merge(unittest.TestCase):
    def test_first_boot(self):
        out = ba.merge_authorized_keys("", KA + "\n")
        self.assertEqual(out, f"{ba.BEGIN}\n{KA}\n{ba.END}\n")

    def test_image_keys_replaced_device_keys_kept(self):
        current = f"{ba.BEGIN}\n{KA}\n{ba.END}\n# mine\n{KC}\n"
        out = ba.merge_authorized_keys(current, KB + "\n")
        managed, device = ba.split_managed(out)
        self.assertEqual(managed, [KB])          # KA rotated out by the update
        self.assertEqual(device, ["# mine", KC])

    def test_revoked_removed_everywhere(self):
        current = f"{ba.BEGIN}\n{KA}\n{ba.END}\n{KC}\n"
        out = ba.merge_authorized_keys(current, f"{KA}\n{KB}\n", revoked=f"# gone\n{KC}\n{KA}\n")
        self.assertNotIn(blob(KA), out)
        self.assertNotIn(blob(KC), out)
        self.assertIn(KB, out)

    def test_idempotent(self):
        once = ba.merge_authorized_keys(f"{KC}\n", f"{KA}\n")
        self.assertEqual(once, ba.merge_authorized_keys(once, f"{KA}\n"))

    def test_legacy_file_without_markers_is_device_part(self):
        out = ba.merge_authorized_keys(f"{KC}\n", "")
        self.assertEqual(ba.split_managed(out), ([], [KC]))

    def test_add_device_keys(self):
        text, n = ba.add_device_keys(f"{KA}", f"{KA}\n{KB}\n{KC}\n", revoked=KC)
        self.assertEqual(n, 1)
        self.assertEqual(text, f"{KA}\n{KB}\n")
        self.assertEqual(ba.add_device_keys(text, KB), (text, 0))


class Psk(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(ba.valid_psk("abcd-efgh-jkmn"))
        self.assertTrue(ba.valid_psk("x" * 63))
        for bad in ("short", "x" * 64, "tab\there12", "zażółć1234", None):
            self.assertFalse(ba.valid_psk(bad), bad)

    def test_read_first_line_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "psk"
            p.write_text("abcd-efgh-jkmn\r\nignored\n")
            self.assertEqual(ba.read_psk(p), "abcd-efgh-jkmn")
            p.write_text("short\n")
            self.assertIsNone(ba.read_psk(p))
            self.assertIsNone(ba.read_psk(Path(d) / "missing"))


class Provisioning(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.boot = self.d / "boot/beta-provision"
        self.boot.mkdir(parents=True)
        self.auth = self.d / "home/root/.ssh/authorized_keys"
        self.psk = self.d / "data/beta-netd/hotspot-psk"
        self.image = self.d / "image_keys"
        self.image.write_text(f"# team\n{KA}\n")
        self.revoked = self.d / "revoked"
        self.revoked.write_text(f"{KC}\n")

    def sync(self):
        return ba.sync(str(self.auth), str(self.image), str(self.revoked),
                       str(self.boot), str(self.psk))

    def test_boot_import_then_secrets_deleted(self):
        (self.boot / "hotspot-psk").write_text("k7rm-x2qa-9fdh\n")
        (self.boot / "authorized_keys").write_text(f"{KB}\n{KC}\n")
        out = self.sync()
        self.assertEqual(ba.split_managed(out), ([KA], [KB]))   # KC revoked
        self.assertEqual(self.psk.read_text(), "k7rm-x2qa-9fdh\n")
        self.assertEqual(oct(self.psk.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(self.auth.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(self.auth.parent.stat().st_mode & 0o777), "0o700")
        self.assertEqual(list(self.boot.iterdir()), [])

    def test_keys_survive_reboot_and_image_rotation(self):
        (self.boot / "authorized_keys").write_text(f"{KB}\n")
        self.sync()
        self.image.write_text("")                    # OTA update drops the team key
        out = self.sync()
        self.assertEqual(ba.split_managed(out), ([], [KB]))

    def test_invalid_psk_ignored_but_removed(self):
        (self.boot / "hotspot-psk").write_text("short\n")
        self.sync()
        self.assertFalse(self.psk.exists())
        self.assertFalse((self.boot / "hotspot-psk").exists())

    def test_no_boot_dir(self):
        self.boot.rmdir()
        out = self.sync()
        self.assertEqual(ba.split_managed(out), ([KA], []))

    def test_usb_sets_psk_only(self):
        usb = self.d / "usb/beta-provision"
        usb.mkdir(parents=True)
        (usb / "hotspot-psk").write_text("k7rm-x2qa-9fdh\n")
        (usb / "authorized_keys").write_text(f"{KB}\n")
        self.assertTrue(ba.import_usb(usb, self.psk))
        self.assertEqual(ba.read_psk(self.psk), "k7rm-x2qa-9fdh")
        self.assertFalse(self.auth.exists())
        self.assertTrue((usb / "hotspot-psk").exists())   # read-only medium: untouched
        (usb / "hotspot-psk").write_text("bad\n")
        self.assertFalse(ba.import_usb(usb, self.psk))


class NetdPassword(unittest.TestCase):
    def make(self, d, psk=None, image_salt=None):
        cfg = bn.Config(None)
        cfg.psk_file = os.path.join(d, "hotspot-psk")
        cfg.salt_file = os.path.join(d, "image-salt")
        cfg.data_salt_file = os.path.join(d, "data-salt")
        if psk is not None:
            Path(cfg.psk_file).write_text(psk + "\n")
        if image_salt is not None:
            Path(cfg.salt_file).write_text(image_salt + "\n")
        with mock.patch.object(bn, "read_serial", return_value="10000000abcd1234"):
            return bn.Netd(cfg)

    def test_provisioned_password_wins(self):
        with tempfile.TemporaryDirectory() as d:
            n = self.make(d, psk="k7rm-x2qa-9fdh", image_salt="s")
            self.assertEqual((n.ssid, n.password, n.password_source),
                             ("beta-robot-1234", "k7rm-x2qa-9fdh", "owner"))
            self.assertFalse(os.path.exists(os.path.join(d, "data-salt")))

    def test_invalid_provisioned_password_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            n = self.make(d, psk="short", image_salt="s")
            self.assertEqual(n.password, bn.ap_credentials("10000000abcd1234", "s")[1])
            self.assertEqual(n.password_source, "image salt")

    def test_factory_default_without_anything(self):
        with tempfile.TemporaryDirectory() as d:
            n = self.make(d)
            self.assertEqual(n.password_source, "default")


class HostTool(unittest.TestCase):
    def test_generated_psk(self):
        psk = creds.generate_psk()
        self.assertRegex(psk, r"^[a-km-np-z2-9]{4}-[a-km-np-z2-9]{4}-[a-km-np-z2-9]{4}$")
        self.assertTrue(ba.valid_psk(psk))
        self.assertNotEqual(psk, creds.generate_psk())

    def test_provision_roundtrip_with_robot_import(self):
        with tempfile.TemporaryDirectory() as d:
            boot = Path(d) / "boot"
            boot.mkdir()
            with redirect_stdout(io.StringIO()):
                creds.main(["provision", str(boot), "--key", self.keyfile(d)])
            psk = (boot / "beta-provision/hotspot-psk").read_text().strip()
            self.assertEqual(oct((boot / "beta-provision/hotspot-psk").stat().st_mode & 0o777),
                             "0o600")
            auth, pskf = Path(d) / "auth", Path(d) / "psk"
            ba.import_boot(boot / "beta-provision", auth, pskf)
            self.assertEqual(ba.read_psk(pskf), psk)
            self.assertEqual(ba.key_lines(auth.read_text()), [KA])

    def test_provision_rejects_bad_input(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                creds.provision(d, psk="short")
            with self.assertRaises(SystemExit):
                creds.provision(d, key_texts=["not a key"])
            with self.assertRaises(SystemExit):
                creds.provision(os.path.join(d, "missing"))
            with self.assertRaises(SystemExit):
                creds.provision(d, no_psk=True)

    def test_derive_matches_robot(self):
        with tempfile.TemporaryDirectory() as d:
            salt = Path(d) / "ap-salt"
            salt.write_text("private\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                creds.main(["derive", "10000000abcd1234", "--salt-file", str(salt)])
            ssid, pw = bn.ap_credentials("10000000abcd1234", "private")
            self.assertIn(f"ssid:     {ssid}", buf.getvalue())
            self.assertIn(f"password: {pw}", buf.getvalue())

    @staticmethod
    def keyfile(d):
        p = Path(d) / "id.pub"
        p.write_text(KA + "\n")
        return str(p)


class HostnameTests(unittest.TestCase):
    def test_default_gets_serial_suffix(self):
        self.assertEqual(ba.robot_hostname("beta-robot", "10000000ABCD12EF"), "beta-robot-12ef")

    def test_custom_or_unknown_serial_kept(self):
        self.assertEqual(ba.robot_hostname("lab-bot", "10000000abcd1234"), "lab-bot")
        self.assertEqual(ba.robot_hostname("beta-robot-1234", "10000000abcd1234"), "beta-robot-1234")
        self.assertEqual(ba.robot_hostname("beta-robot", ""), "beta-robot")

    def test_apply_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            hn, sn = os.path.join(d, "hostname"), os.path.join(d, "serial")
            Path(hn).write_text("beta-robot\n")
            Path(sn).write_text("10000000abcd1234\0")
            names = []
            ba.apply_hostname(hn, sn, sethostname=names.append)
            self.assertEqual((Path(hn).read_text(), names), ("beta-robot-1234\n", ["beta-robot-1234"]))


if __name__ == "__main__":
    unittest.main()
