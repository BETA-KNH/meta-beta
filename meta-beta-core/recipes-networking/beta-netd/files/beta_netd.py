#!/usr/bin/env python3
"""beta-netd: robot-hosted hotspot, WiFi provisioning and update upload.

Policy
------
* After boot, NetworkManager gets ``grace_s`` seconds to join a known network.
* No network: the robot raises its own hotspot (WPA2, per-device SSID/password)
  and keeps it up.
* Joined to a network: the hotspot may be raised on demand and is shut down
  again after ``idle_off_s`` seconds without a connected client.
* ``mode = apsta``: hotspot lives on a virtual interface next to ``wlan0``
  (both share one radio and therefore one channel). If it cannot be brought
  up, the daemon degrades to ``mode = fallback`` (hotspot on ``wlan0`` only
  while no network is joined).

A small HTTP API/UI (only reachable from the hotspot subnet unless
``allow_lan`` is set) lists networks, adds WiFi profiles and accepts RAUC
bundles. Everything talks to NetworkManager through ``nmcli``.
"""

import argparse
import base64
import configparser
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("beta-netd")

HOTSPOT_CON = "beta-hotspot"
DEFAULT_CONFIG = "/etc/beta-netd.conf"

DEFAULTS = {
    "mode": "apsta",              # apsta | fallback
    "country": "PL",
    "sta_iface": "wlan0",
    "ap_iface": "uap0",           # virtual interface used in apsta mode
    "ap_address": "10.42.0.1",
    "ap_band": "bg",              # fallback mode only; empty = let NM choose
    "ssid_prefix": "beta-robot",
    "dns_name": "beta.lan",                        # name the hotspot's DNS answers with ap_address
    "default_psk": "beta-robot",                   # factory password until the owner changes it
    "psk_file": "/data/beta-netd/hotspot-psk",     # password set by the owner (panel, USB or boot partition)
    "salt_file": "/etc/beta-netd/salt",            # private salt baked into the image
    "data_salt_file": "/data/beta-netd/salt",      # random per-device salt, created on first boot
    "grace_s": "60",
    "lost_s": "30",
    "idle_off_s": "300",
    "retry_s": "180",
    "retry_wait_s": "30",
    "poll_s": "5",
    "http_port": "80",
    "allow_lan": "false",
    "ui_file": "/usr/share/beta-netd/index.html",
    "upload_dir": "/home/.beta-update",   # /home is grown to the whole disk
    "request_file": "/run/beta-netd/request-hotspot",
    "reboot_after_update": "true",
}


# --------------------------------------------------------------------------
# pure helpers (unit tested)
# --------------------------------------------------------------------------

def split_terse(line):
    """Split one line of ``nmcli -t`` output, honouring ``\\:`` and ``\\\\``."""
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def parse_scan(output):
    """Parse ``nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list`` output."""
    best = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        fields = split_terse(line)
        if len(fields) < 3 or not fields[0]:
            continue
        ssid, signal, security = fields[0], fields[1], fields[2]
        try:
            sig = int(signal)
        except ValueError:
            sig = 0
        sec = "open" if security in ("", "--") else security
        cur = best.get(ssid)
        if cur is None or sig > cur["signal"]:
            best[ssid] = {"ssid": ssid, "signal": sig, "security": sec}
    return sorted(best.values(), key=lambda n: (-n["signal"], n["ssid"]))


def key_mgmt_for(security):
    """Pick the NetworkManager key-mgmt for an nmcli SECURITY string."""
    sec = security or ""
    if sec in ("", "open"):
        return None
    if "WPA3" in sec and "WPA2" not in sec and "WPA1" not in sec:
        return "sae"
    return "wpa-psk"


def parse_device_status(output):
    """Parse ``nmcli -t -f DEVICE,STATE,CONNECTION device status``."""
    devices = {}
    for line in output.splitlines():
        fields = split_terse(line)
        if len(fields) >= 3 and fields[0]:
            devices[fields[0]] = {"state": fields[1], "connection": fields[2]}
    return devices


def count_stations(station_dump):
    """Number of associated clients in ``iw dev X station dump`` output."""
    return sum(1 for line in station_dump.splitlines() if line.startswith("Station "))


def ap_credentials(serial, salt, prefix="beta-robot"):
    """Per-device hotspot SSID and password derived from serial and salt.

    Unique per robot, but only as secret as ``salt``: use a private salt for
    production builds (see recipe).
    """
    suffix = "".join(c for c in serial if c.isalnum())[-4:].upper() or "0000"
    digest = hashlib.sha256(f"{salt}:{serial}".encode()).digest()
    password = base64.b32encode(digest).decode().rstrip("=")[:12].lower()
    return f"{prefix}-{suffix}", password


def unique_ssid(prefix, serial, visible):
    """Hotspot SSID not already on air: last 4 serial characters, more if taken."""
    chars = "".join(c for c in serial if c.isalnum()).upper() or "0000"
    taken = set(visible)
    for n in range(4, len(chars) + 1):
        name = f"{prefix}-{chars[-n:]}"
        if len(name.encode()) <= 32 and name not in taken:
            return name
    base = f"{prefix}-{chars}"
    for i in range(2, 22):                       # bounded: neighbours cannot make this loop
        name = f"{base}-{i}"
        if len(name.encode()) <= 32 and name not in taken:
            return name
    return f"{prefix}-{chars[-4:]}"             # give up: the deterministic name


def parse_release(text):
    """``KEY=value`` lines of /etc/beta-release."""
    out = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            out[key.strip()] = value.strip().strip('"')
    return out


def parse_slots(data):
    """Slot name, boot status and state from ``rauc status --output-format=json``."""
    slots = []
    for entry in data.get("slots", []) if isinstance(data, dict) else []:
        for name, info in entry.items():
            if info.get("bootname"):
                slots.append({"name": info["bootname"], "boot": info.get("boot_status"),
                              "state": info.get("state")})
    return sorted(slots, key=lambda s: s["name"])


def system_info(root="/"):
    """Release, uptime, temperature, free space and health of this robot."""
    root = Path(root)

    def text(path):
        try:
            return (root / path).read_text()
        except (OSError, UnicodeDecodeError):
            return ""

    release = parse_release(text("etc/beta-release"))
    info = {"version": release.get("VERSION"), "git": release.get("GIT"),
            "robot": release.get("ROBOT"), "machine": release.get("MACHINE"),
            "verified": (root / "var/lib/beta-health/verified").exists()}
    try:
        info["uptime_s"] = int(float(text("proc/uptime").split()[0]))
    except (IndexError, ValueError):
        info["uptime_s"] = None
    try:
        info["temp_c"] = round(int(text("sys/class/thermal/thermal_zone0/temp")) / 1000, 1)
    except ValueError:
        info["temp_c"] = None
    for key, mount in (("free_home_mb", "home"), ("free_data_mb", "data")):
        try:
            info[key] = shutil.disk_usage(root / mount).free // (1024 * 1024)
        except OSError:
            info[key] = None
    return info


LOG_UNITS = ("beta-netd", "beta-access", "beta-health", "beta-usb-update@*",
             "NetworkManager", "rauc", "rauc-mark-good", "dropbear@*")
MAX_LOG = 2 * 1024 * 1024


def log_commands():
    journal = ["journalctl", "-b", "--no-pager", "-n", "3000"]
    for unit in LOG_UNITS:
        journal += ["-u", unit]
    return [["cat", "/etc/beta-release"], ["rauc", "status", "--detailed"],
            ["nmcli", "device", "status"], ["systemctl", "--failed", "--no-pager"],
            journal, ["dmesg"]]


def collect_logs(runner):
    """Plain-text diagnostic report; each section capped so one cannot crowd out others."""
    commands = log_commands()
    cap = MAX_LOG // len(commands)
    parts = []
    for cmd in commands:
        rc, out, err = runner(cmd, timeout=20)
        body = out if rc == 0 else f"{out}\n[exit {rc}] {err}"
        parts.append(f"===== {' '.join(cmd[:3])} =====\n{body[-cap:]}\n")
    return "".join(parts)


def find_bundle(root):
    """Newest ``*.raucb`` in ``root`` or ``root/beta-update`` (by name)."""
    root = Path(root)
    candidates = []
    for d in (root, root / "beta-update"):
        if d.is_dir():
            candidates += [p for p in d.glob("*.raucb") if p.is_file()]
    return sorted(candidates, key=lambda p: p.name)[-1] if candidates else None


def client_allowed(addr, ap_subnet, allow_lan=False):
    """Only loopback and the hotspot subnet may use the API by default."""
    if allow_lan:
        return True
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_loopback or ip in ipaddress.ip_network(ap_subnet, strict=False)


def host_allowed(host_header, names=("localhost",)):
    """Reject DNS rebinding: the Host header must be an IP literal or a local name."""
    if not host_header:
        return False
    host = host_header.strip()
    if host.startswith("["):
        host = host[1:host.find("]")] if "]" in host else host[1:]
    elif host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    host = host.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return host in names


def origin_allowed(origin, host_header):
    """A browser-sent Origin must be this very service (same origin)."""
    if not origin:
        return True
    return origin.split("://", 1)[-1].lower() == (host_header or "").strip().lower()


def valid_psk(psk):
    """WPA2 passphrase: 8..63 printable ASCII characters."""
    return (isinstance(psk, str) and 8 <= len(psk) <= 63
            and all(32 <= ord(c) <= 126 for c in psk))


def write_private(path, text, mode=0o600):
    """Atomically replace ``path`` (parents created 0700)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_psk(path):
    """Provisioned hotspot password (first line), or None if missing/invalid."""
    try:
        lines = Path(path).read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    psk = lines[0].rstrip("\r") if lines else ""
    if 8 <= len(psk) <= 63 and all(32 <= ord(c) <= 126 for c in psk):
        return psk
    log.error("%s: not a valid WPA2 password (8-63 printable ASCII), ignored", path)
    return None


def load_or_create_salt(private_path, data_path):
    """Hotspot salt: baked private salt, else a random per-device secret in /data.

    Never falls back to a public constant. If nothing can be persisted the salt
    is random per boot (the hotspot password then changes on every boot).
    """
    for path in (private_path, data_path):
        try:
            value = Path(path).read_text().strip()
            if value:
                return value
        except OSError:
            pass
    value = secrets.token_hex(16)
    try:
        Path(data_path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(data_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(value + "\n")
        log.info("generated per-device hotspot secret in %s", data_path)
    except OSError as exc:
        log.error("cannot persist hotspot secret (%s); password will change on every boot", exc)
    return value


def local_allowed(local_addr, ap_address, allow_lan=False):
    """The request must arrive on the hotspot address (or loopback), so a
    station-side network that overlaps the AP subnet cannot reach the API."""
    if allow_lan:
        return True
    try:
        ip = ipaddress.ip_address(local_addr)
    except ValueError:
        return False
    return ip.is_loopback or ip == ipaddress.ip_address(ap_address)


MAX_UPLOAD = 2 * 1024 ** 3      # hard cap on a staged bundle


def upload_deadline(length, min_rate=64 * 1024, floor=120):
    """Seconds an upload of ``length`` bytes may take (minimum average 64 KiB/s)."""
    return max(floor, length / min_rate)


def read_serial():
    try:
        raw = Path("/sys/firmware/devicetree/base/serial-number").read_bytes()
        value = raw.rstrip(b"\0").decode().strip()
        if value:
            return value
    except OSError:
        pass
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("Serial"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def run(cmd, timeout=30):
    log.debug("run: %s", " ".join(cmd))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout, p.stderr


class Config:
    def __init__(self, path=None):
        parser = configparser.ConfigParser()
        parser["netd"] = DEFAULTS
        if path and os.path.exists(path):
            parser.read(path)
        s = parser["netd"]
        self.mode = s["mode"]
        self.country = s["country"]
        self.sta_iface = s["sta_iface"]
        self.ap_iface = s["ap_iface"]
        self.ap_address = s["ap_address"]
        self.ap_band = s["ap_band"]
        self.ssid_prefix = s["ssid_prefix"]
        self.psk_file = s["psk_file"]
        self.default_psk = s["default_psk"]
        self.dns_name = s["dns_name"].lower()
        self.salt_file = s["salt_file"]
        self.data_salt_file = s["data_salt_file"]
        self.grace_s = s.getfloat("grace_s")
        self.lost_s = s.getfloat("lost_s")
        self.idle_off_s = s.getfloat("idle_off_s")
        self.retry_s = s.getfloat("retry_s")
        self.retry_wait_s = s.getfloat("retry_wait_s")
        self.poll_s = s.getfloat("poll_s")
        self.http_port = s.getint("http_port")
        self.allow_lan = s.getboolean("allow_lan")
        self.ui_file = s["ui_file"]
        self.upload_dir = s["upload_dir"]
        self.request_file = s["request_file"]
        self.reboot_after_update = s.getboolean("reboot_after_update")

    @property
    def ap_subnet(self):
        return f"{self.ap_address}/24"


# --------------------------------------------------------------------------
# daemon
# --------------------------------------------------------------------------

class Netd:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mode = cfg.mode
        self.serial = read_serial()
        # Password precedence: set by the owner (panel / USB / boot partition),
        # else derived from a private image salt if the builder baked one in,
        # else the factory default (shown as a warning in the panel).
        psk = read_psk(cfg.psk_file)
        if psk:
            self.password_source = "owner"
            salt = ""
        elif os.path.exists(cfg.salt_file):
            self.password_source = "image salt"
            salt = load_or_create_salt(cfg.salt_file, cfg.data_salt_file)
        else:
            self.password_source = "default"
            salt = ""
        self.ssid, self.password = ap_credentials(self.serial, salt, cfg.ssid_prefix)
        if psk:
            self.password = psk
        elif self.password_source == "default":
            self.password = cfg.default_psk
        hostname = socket.gethostname().lower()
        self.hostnames = {"localhost", hostname, hostname + ".local", cfg.dns_name}
        self.update_lock = threading.Lock()
        self.log_lock = threading.Lock()
        self.stop = threading.Event()
        self.lock = threading.RLock()       # serialises radio operations
        self.job = {"state": "idle", "message": ""}
        self.update = {"state": "idle", "message": ""}
        self.boot = time.monotonic()
        self.last_connected = self.boot
        self.ap_since = 0.0
        self.last_client = 0.0

    # -- NetworkManager / radio state ------------------------------------

    def devices(self):
        rc, out, _ = run(["nmcli", "-t", "-f", "DEVICE,STATE,CONNECTION",
                          "device", "status"])
        return parse_device_status(out) if rc == 0 else {}

    def sta_connected(self):
        dev = self.devices().get(self.cfg.sta_iface)
        return bool(dev and dev["state"] == "connected"
                    and dev["connection"] != HOTSPOT_CON)

    def sta_info(self):
        dev = self.devices().get(self.cfg.sta_iface, {})
        connected = dev.get("state") == "connected" and dev.get("connection") != HOTSPOT_CON
        info = {"connected": connected, "connection": dev.get("connection", "") if connected else ""}
        if connected:
            rc, out, _ = run(["nmcli", "-t", "-g", "IP4.ADDRESS", "device", "show",
                              self.cfg.sta_iface])
            info["ip"] = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
        return info

    def ap_iface(self):
        return self.cfg.ap_iface if self.mode == "apsta" else self.cfg.sta_iface

    def ap_is_up(self):
        dev = self.devices().get(self.ap_iface())
        return bool(dev and dev["state"] == "connected" and dev["connection"] == HOTSPOT_CON)

    def ap_clients(self):
        rc, out, _ = run(["iw", "dev", self.ap_iface(), "station", "dump"])
        return count_stations(out) if rc == 0 else 0

    def scan(self):
        run(["nmcli", "device", "wifi", "rescan", "ifname", self.cfg.sta_iface], timeout=15)
        rc, out, _ = run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi",
                          "list", "ifname", self.cfg.sta_iface, "--rescan", "no"])
        return parse_scan(out) if rc == 0 else []

    def set_regdomain(self):
        rc, _, err = run(["iw", "reg", "set", self.cfg.country])
        if rc != 0:
            log.warning("iw reg set %s failed: %s", self.cfg.country, err.strip())

    # -- hotspot ---------------------------------------------------------

    def _ensure_ap_profile(self):
        run(["nmcli", "connection", "delete", HOTSPOT_CON])
        cmd = ["nmcli", "connection", "add", "type", "wifi", "ifname", "*",
               "con-name", HOTSPOT_CON, "autoconnect", "no", "ssid", self.ssid,
               "802-11-wireless.mode", "ap",
               "ipv4.method", "shared", "ipv4.addresses", self.cfg.ap_subnet,
               "ipv6.method", "ignore",
               "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", self.password]
        if self.mode == "fallback" and self.cfg.ap_band:
            cmd += ["802-11-wireless.band", self.cfg.ap_band]
        rc, _, err = run(cmd)
        if rc != 0:
            raise RuntimeError(f"cannot create hotspot profile: {err.strip()}")

    def bring_up_ap(self):
        with self.lock:
            try:
                visible = [n["ssid"] for n in self.scan()]
                self.ssid = unique_ssid(self.cfg.ssid_prefix, self.serial, visible)
            except Exception as exc:              # scanning is best effort
                log.warning("SSID collision check skipped: %s", exc)
            log.info("bringing up hotspot %s (mode=%s)", self.ssid, self.mode)
            try:
                self._ensure_ap_profile()
                if self.mode == "apsta":
                    rc, _, _ = run(["ip", "link", "show", self.cfg.ap_iface])
                    if rc != 0:
                        rc, _, err = run(["iw", "dev", self.cfg.sta_iface, "interface", "add",
                                          self.cfg.ap_iface, "type", "__ap"])
                        if rc != 0:
                            raise RuntimeError(f"cannot create {self.cfg.ap_iface}: {err.strip()}")
                rc, _, err = run(["nmcli", "connection", "up", HOTSPOT_CON, "ifname",
                                  self.ap_iface()], timeout=45)
                if rc != 0:
                    raise RuntimeError(err.strip())
            except RuntimeError as exc:
                log.error("hotspot failed: %s", exc)
                if self.mode == "apsta":
                    log.warning("degrading to fallback mode (hotspot on %s only)",
                                self.cfg.sta_iface)
                    self.mode = "fallback"
                    if not self.sta_connected():
                        return self.bring_up_ap()
                return False
            now = time.monotonic()
            self.ap_since = self.last_client = now
            return True

    def tear_down_ap(self):
        with self.lock:
            log.info("shutting down hotspot")
            run(["nmcli", "connection", "down", HOTSPOT_CON])
            if self.mode == "apsta":
                run(["iw", "dev", self.cfg.ap_iface, "del"])

    def _retry_sta(self):
        """Fallback mode: drop the hotspot briefly and let NM rejoin a network."""
        log.info("no client on hotspot, retrying known networks")
        self.tear_down_ap()
        deadline = time.monotonic() + self.cfg.retry_wait_s
        while time.monotonic() < deadline and not self.stop.is_set():
            if self.sta_connected():
                return
            self.stop.wait(2)
        self.bring_up_ap()

    # -- provisioning jobs ---------------------------------------------------

    def connect_async(self, ssid, password, security, hidden=False):
        if self.job["state"] == "running":
            return False
        self.job = {"state": "running", "message": f"connecting to {ssid}"}
        threading.Thread(target=self._connect, args=(ssid, password, security, hidden),
                         daemon=True).start()
        return True

    def _connect(self, ssid, password, security, hidden):
        name = f"beta-{ssid}"[:60]
        with self.lock:
            had_ap = self.ap_is_up()
            if had_ap and self.mode == "fallback":
                self.tear_down_ap()      # same radio: the client is dropped here
            run(["nmcli", "connection", "delete", name])
            cmd = ["nmcli", "connection", "add", "type", "wifi", "ifname", self.cfg.sta_iface,
                   "con-name", name, "ssid", ssid, "connection.autoconnect", "yes",
                   "connection.autoconnect-retries", "0"]
            if hidden:
                cmd += ["802-11-wireless.hidden", "yes"]
            kmgmt = key_mgmt_for(security) if password or security else None
            if password and kmgmt is None:
                kmgmt = "wpa-psk"
            if kmgmt:
                cmd += ["wifi-sec.key-mgmt", kmgmt, "wifi-sec.psk", password or ""]
            rc, _, err = run(cmd)
            if rc == 0:
                rc, _, err = run(["nmcli", "connection", "up", name, "ifname",
                                  self.cfg.sta_iface], timeout=60)
            if rc == 0:
                self.job = {"state": "ok", "message": f"connected to {ssid}"}
                self.last_connected = time.monotonic()
                return
            run(["nmcli", "connection", "delete", name])
            self.job = {"state": "error", "message": err.strip() or "connection failed"}
            if had_ap:
                self.bring_up_ap()

    def forget(self, ssid):
        rc, _, err = run(["nmcli", "connection", "delete", f"beta-{ssid}"[:60]])
        return rc == 0, err.strip()

    def known_networks(self):
        rc, out, _ = run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
        names = []
        if rc == 0:
            for line in out.splitlines():
                f = split_terse(line)
                if len(f) >= 2 and f[1] == "802-11-wireless" and f[0] != HOTSPOT_CON:
                    names.append(f[0])
        return names

    # -- updates -----------------------------------------------------------

    def begin_receive(self):
        """Claim the (single) update slot before any byte is written."""
        with self.update_lock:
            if self.update["state"] in ("receiving", "running"):
                return False
            self.update = {"state": "receiving", "message": "receiving upload"}
            return True

    def abort_receive(self, message):
        with self.update_lock:
            self.update = {"state": "error", "message": message}

    def install_bundle_async(self, path):
        with self.update_lock:
            self.update = {"state": "running", "message": "installing"}
        threading.Thread(target=self._install, args=(path,), daemon=True).start()
        return True

    def _install(self, path):
        rc, out, err = run(["rauc", "install", str(path)], timeout=3600)
        try:
            os.unlink(path)
        except OSError:
            pass
        tail = "\n".join((out + err).strip().splitlines()[-5:])
        if rc == 0:
            self.update = {"state": "ok", "message": "installed; rebooting" if
                           self.cfg.reboot_after_update else "installed; reboot to apply"}
            if self.cfg.reboot_after_update:
                time.sleep(3)
                run(["systemctl", "reboot"])
        else:
            self.update = {"state": "error", "message": tail or "rauc install failed"}

    def rauc_status(self):
        rc, out, _ = run(["rauc", "status", "--output-format=json"], timeout=10)
        if rc != 0:
            return {}
        try:
            data = json.loads(out)
        except ValueError:
            return {}
        return {"booted": data.get("booted"), "compatible": data.get("compatible"),
                "slots": parse_slots(data)}

    # -- policy loop ---------------------------------------------------------

    def take_request(self):
        try:
            os.unlink(self.cfg.request_file)
            return True
        except OSError:
            return False

    def tick(self):
        now = time.monotonic()
        requested = self.take_request()
        if self.job["state"] == "running" or self.update["state"] == "running":
            return
        connected = self.sta_connected()
        ap = self.ap_is_up()
        if connected:
            self.last_connected = now
        if not connected:
            if now - self.boot < self.cfg.grace_s:
                return
            if not ap and now - self.last_connected >= self.cfg.lost_s:
                self.bring_up_ap()
            elif (ap and self.mode == "fallback" and self.ap_clients() == 0
                  and now - self.ap_since >= self.cfg.retry_s):
                self._retry_sta()
            return
        if requested and not ap:
            self.bring_up_ap()
            return
        if ap:
            if self.ap_clients() > 0:
                self.last_client = now
            elif now - self.last_client >= self.cfg.idle_off_s:
                self.tear_down_ap()

    def loop(self):
        self.set_regdomain()
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception:       # keep the daemon alive whatever happens
                log.exception("tick failed")
            self.stop.wait(self.cfg.poll_s)

    def set_hotspot_password(self, new):
        """Persist a new hotspot password and restart the hotspot with it."""
        if not valid_psk(new):
            raise ValueError("password must be 8-63 printable ASCII characters")
        write_private(self.cfg.psk_file, new + "\n")
        with self.lock:
            self.password = new
            self.password_source = "owner"
        threading.Thread(target=self._restart_ap, daemon=True).start()

    def _restart_ap(self):
        time.sleep(2)                    # let the HTTP response reach the client
        if self.ap_is_up():
            self.tear_down_ap()
            self.bring_up_ap()

    def status(self):
        return {
            "serial": self.serial,
            "password_default": self.password_source == "default",
            "hotspot": {"ssid": self.ssid, "up": self.ap_is_up(), "mode": self.mode,
                        "clients": self.ap_clients() if self.ap_is_up() else 0},
            "sta": self.sta_info(),
            "known": self.known_networks(),
            "job": self.job,
            "update": self.update,
            "rauc": self.rauc_status(),
            "system": system_info(),
        }


# --------------------------------------------------------------------------
# HTTP API
# --------------------------------------------------------------------------

def make_handler(netd):
    cfg = netd.cfg

    class Handler(BaseHTTPRequestHandler):
        server_version = "beta-netd"
        timeout = 60                       # per socket operation; stops stalled clients

        def version_string(self):
            return "beta-netd"

        def log_message(self, fmt, *args):
            log.debug("http: " + fmt, *args)

        def _send(self, code, payload, ctype="application/json"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self, post=False):
            """Network, Host (anti DNS-rebinding) and, for writes, CSRF checks."""
            host = self.headers.get("Host", "")
            ok = (client_allowed(self.client_address[0], cfg.ap_subnet, cfg.allow_lan)
                  and local_allowed(self.request.getsockname()[0], cfg.ap_address,
                                    cfg.allow_lan)
                  and host_allowed(host, netd.hostnames))
            if ok and post:
                # A custom header forces a CORS preflight for cross-site pages,
                # which this server never grants.
                ok = (self.headers.get("X-Beta-Request") == "1"
                      and origin_allowed(self.headers.get("Origin"), host))
            if not ok:
                self._send(403, {"error": "forbidden"})
            return ok

        def _length(self, limit=None):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ValueError("bad Content-Length")
            if length < 0 or (limit is not None and length > limit):
                raise ValueError("bad or oversized Content-Length")
            return length

        def _json_body(self):
            length = self._length(8192)
            return json.loads(self.rfile.read(length) or b"{}")

        def do_GET(self):
            if not self._allowed():
                return
            if self.path in ("/", "/index.html"):
                try:
                    self._send(200, Path(cfg.ui_file).read_bytes(), "text/html; charset=utf-8")
                except OSError:
                    self._send(404, {"error": "ui not installed"})
            elif self.path == "/api/status":
                self._send(200, netd.status())
            elif self.path == "/api/logs":
                # custom header: only the panel's own script, never a plain link
                if self.headers.get("X-Beta-Request") != "1":
                    return self._send(403, {"error": "forbidden"})
                if not netd.log_lock.acquire(blocking=False):
                    return self._send(409, {"error": "log report already running"})
                try:
                    report = collect_logs(run)
                finally:
                    netd.log_lock.release()
                self._send(200, report.encode(errors="replace"), "text/plain; charset=utf-8")
            elif self.path == "/api/networks":
                self._send(200, {"networks": netd.scan()})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._allowed(post=True):
                return
            try:
                if self.path == "/api/connect":
                    req = self._json_body()
                    ssid = str(req.get("ssid", "")).strip()
                    if not ssid or len(ssid.encode()) > 32:
                        return self._send(400, {"error": "invalid ssid"})
                    password = str(req.get("password", ""))
                    if password and not 8 <= len(password) <= 63:
                        return self._send(400, {"error": "password must be 8-63 characters"})
                    ok = netd.connect_async(ssid, password, str(req.get("security", "")),
                                            bool(req.get("hidden")))
                    return self._send(202 if ok else 409,
                                      {"started": ok, "job": netd.job})
                if self.path == "/api/forget":
                    req = self._json_body()
                    ok, msg = netd.forget(str(req.get("ssid", "")))
                    return self._send(200 if ok else 400, {"ok": ok, "message": msg})
                if self.path == "/api/hotspot-password":
                    req = self._json_body()
                    netd.set_hotspot_password(str(req.get("password", "")))
                    return self._send(200, {"ok": True})
                if self.path == "/api/update":
                    return self._upload()
            except (ValueError, json.JSONDecodeError) as exc:
                return self._send(400, {"error": str(exc)})
            self._send(404, {"error": "not found"})

        def _upload(self):
            try:
                length = self._length(MAX_UPLOAD)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            if length == 0:
                return self._send(400, {"error": "empty upload"})
            if not netd.begin_receive():
                return self._send(409, {"error": "an update is already in progress"})
            path = None
            handed_off = False
            try:
                os.makedirs(cfg.upload_dir, mode=0o700, exist_ok=True)
                free = shutil.disk_usage(cfg.upload_dir).free
                if length > free - 16 * 1024 * 1024:
                    netd.abort_receive("not enough space on the data partition")
                    return self._send(507, {"error": f"not enough space ({free} bytes free)"})
                # unique, O_EXCL, 0600: concurrent or stale uploads never share a file
                fd, name = tempfile.mkstemp(prefix="upload-", suffix=".raucb",
                                            dir=cfg.upload_dir)
                path = Path(name)
                deadline = time.monotonic() + min(upload_deadline(length), 3600)
                remaining = length
                with os.fdopen(fd, "wb") as fh:
                    while remaining:
                        if time.monotonic() > deadline:
                            raise TimeoutError("upload too slow")
                        chunk = self.rfile.read1(min(1 << 20, remaining))  # one recv: deadline is rechecked often
                        if not chunk:
                            break
                        fh.write(chunk)
                        remaining -= len(chunk)
                if remaining:
                    raise ConnectionError("upload interrupted")
                netd.install_bundle_async(path)
                handed_off = True
            except Exception as exc:          # whatever happens, release the slot
                log.warning("upload failed: %s", exc)
                if path:
                    path.unlink(missing_ok=True)
                netd.abort_receive(f"upload failed: {exc}")
                try:
                    code = 408 if isinstance(exc, TimeoutError) else 500
                    self._send(code, {"error": "upload failed"})
                except OSError:
                    pass
                return
            finally:
                if not handed_off and netd.update["state"] == "receiving":
                    netd.abort_receive("upload aborted")
            self._send(202, {"started": True})

    return Handler


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="beta-netd", description=__doc__.split("\n")[0])
    ap.add_argument("-c", "--config", default=DEFAULT_CONFIG)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("run", help="run the daemon (default)")
    sub.add_parser("credentials", help="print this robot's hotspot SSID and password")
    sub.add_parser("hotspot-on", help="ask the running daemon to raise the hotspot")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    cfg = Config(args.config)
    cmd = args.cmd or "run"

    if cmd == "credentials":
        netd = Netd(cfg)
        print(f"ssid:     {netd.ssid}\npassword: {netd.password}\n"
              f"source:   {netd.password_source}\nserial:   {netd.serial}")
        return 0
    if cmd == "hotspot-on":
        Path(cfg.request_file).parent.mkdir(parents=True, exist_ok=True)
        Path(cfg.request_file).touch()
        print("hotspot requested")
        return 0

    netd = Netd(cfg)
    log.info("serial=%s hotspot ssid=%s mode=%s", netd.serial, netd.ssid, netd.mode)
    httpd = ThreadingHTTPServer(("", cfg.http_port), make_handler(netd))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        netd.loop()
    except KeyboardInterrupt:
        pass
    finally:
        netd.stop.set()
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
