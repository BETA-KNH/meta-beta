#!/usr/bin/env python3
"""beta-health: decide whether a freshly installed slot may be marked good.

Runs before systemd's ``boot-complete.target``, which ``rauc-mark-good`` requires.
A rootfs that has not proven itself yet (new flash or new update) must show that
the robot is still reachable: NetworkManager, SSH, beta-netd and the WiFi
device. If it cannot, the robot reboots; U-Boot has already spent one of the
slot's boot attempts and falls back to the other slot when they run out.

A rootfs that passed once is never blocked again: a later failure (antenna,
radio, a service restarting) must not roll a working robot back.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("beta-health")

VERIFIED = "/var/lib/beta-health/verified"       # in the rootfs: gone after an update
STATE = "/data/beta-health/failures.json"        # shared by both slots
DISABLE = "/data/beta-health/disable"            # operator escape hatch
BUILD_FILE = "/etc/beta-build-id"               # unique per image build
OS_RELEASE = "/etc/os-release"
MAX_REBOOTS = 6                                  # both slots, 3 attempts each


def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def unit_active(unit, runner=run):
    return runner(["systemctl", "is-active", "--quiet", unit])[0] == 0


def wifi_present(iface="wlan0", runner=run):
    rc, out = runner(["nmcli", "-t", "-f", "DEVICE,TYPE", "device", "status"])
    return rc == 0 and f"{iface}:wifi" in out.splitlines()


def panel_answers(runner=run):
    rc, out = runner(["python3", "-c",
                      "import urllib.request as u;"
                      "print(u.urlopen('http://127.0.0.1/api/status', timeout=10).status)"])
    return rc == 0 and out.strip() == "200"


def checks(runner=run):
    return {
        "NetworkManager": lambda: unit_active("NetworkManager.service", runner),
        "ssh": lambda: unit_active("dropbear.socket", runner),
        "beta-netd": lambda: unit_active("beta-netd.service", runner),
        "panel": lambda: panel_answers(runner),
        "wifi": lambda: wifi_present(runner=runner),
    }


def wait_healthy(probes, timeout=150, settle=20, interval=5,
                 clock=time.monotonic, sleep=time.sleep):
    """Pass only if all probes succeed and still succeed ``settle`` seconds later.

    Returns the names that failed (empty list = healthy).
    """
    deadline = clock() + timeout
    while True:
        failed = [name for name, probe in probes.items() if not probe()]
        if not failed:
            sleep(settle)
            failed = [name for name, probe in probes.items() if not probe()]
            if not failed:
                return []
        if clock() >= deadline:
            return failed
        sleep(interval)


def image_id(paths=(BUILD_FILE, OS_RELEASE)):
    import hashlib
    h = hashlib.sha256()
    for p in paths:
        try:
            h.update(Path(p).read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:16]


def load_failures(path):
    try:
        data = json.loads(Path(path).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def record_failure(path, key):
    """Persist and return the number of failed boots of image ``key``."""
    data = load_failures(path)
    data[key] = int(data.get(key, 0)) + 1
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, p)
    return data[key]


def evaluate(probes, verified=VERIFIED, state=STATE, disable=DISABLE, key=None,
             reboot=lambda: run(["systemctl", "--no-block", "reboot"]), **wait):
    """Exit code of the service: 0 lets the slot be marked good."""
    if os.path.exists(disable):
        log.warning("%s exists: health gate disabled", disable)
        return 0
    if os.path.exists(verified):
        # a trusted slot is running: failed boots of other images start over
        Path(state).unlink(missing_ok=True)
        return 0
    failed = wait_healthy(probes, **wait)
    if not failed:
        Path(verified).parent.mkdir(parents=True, exist_ok=True)
        Path(verified).write_text("ok\n")
        log.info("new image is healthy")
        return 0
    key = key or image_id()
    try:
        count = record_failure(state, key)
    except OSError as exc:                       # cannot count: never loop blindly
        log.error("unhealthy (%s) and cannot persist state (%s); staying up", failed, exc)
        return 1
    if count > MAX_REBOOTS:
        log.error("unhealthy (%s) after %d boots; staying up for debugging, slot not marked good",
                  ", ".join(failed), count)
        return 1
    log.error("unhealthy (%s), boot %d/%d: rebooting", ", ".join(failed), count, MAX_REBOOTS)
    reboot()
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="beta-health", description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["gate", "check"],
                    help="gate: boot service; check: run the probes once and report")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.cmd == "check":
        results = {n: p() for n, p in checks().items()}
        for name, ok in results.items():
            print(f"{name:16}{'ok' if ok else 'FAILED'}")
        return 0 if all(results.values()) else 1
    return evaluate(checks())


if __name__ == "__main__":
    sys.exit(main())
