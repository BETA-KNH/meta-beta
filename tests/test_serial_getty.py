"""The serial console logs root in only when the marker file exists."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "meta-beta-core/recipes-core/beta-access/files/beta-serial-getty"


class SerialGettyTests(unittest.TestCase):
    def run_getty(self, marker_exists):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "beta-serial-login"
            if marker_exists:
                marker.touch()
            env = dict(os.environ, BETA_SERIAL_MARKER=str(marker), BETA_AGETTY="echo")
            return subprocess.run(["sh", str(SCRIPT), "vt100"], env=env, capture_output=True,
                                  text=True, check=True).stdout.split()

    def test_no_login_by_default(self):
        args = self.run_getty(False)
        self.assertNotIn("--autologin", args)
        self.assertEqual(args[-2:], ["-", "vt100"])

    def test_marker_logs_root_in(self):
        self.assertEqual(self.run_getty(True)[:2], ["--autologin", "root"])


if __name__ == "__main__":
    unittest.main()
