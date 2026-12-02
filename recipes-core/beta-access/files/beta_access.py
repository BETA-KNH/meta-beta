#!/usr/bin/env python3
"""beta-access: SSH keys and first-access provisioning for Beta robots.

Root logs in over SSH with keys only (dropbear runs with ``-s``). Keys come from:

* the image: ``/usr/share/beta-access/authorized_keys`` (team keys, tracked in
  meta-beta). On every boot they replace a marked block in root's
  ``authorized_keys``, so an OTA update adds and removes team keys.
* the device: everything outside that block (``ssh-copy-id``, provisioning).
  It survives updates; keys listed in ``/usr/share/beta-access/revoked_keys``
  are removed from it on every boot.

Provisioning (see docs/access.md): ``tools/beta-credentials provision`` writes a
``beta-provision/`` directory with ``hotspot-psk`` and/or ``authorized_keys``.

* On the FAT boot partition it is imported on the next boot (both files) and
  then deleted. Writing to the boot partition needs the SD card / eMMC, i.e.
  the same physical access that could replace the whole system anyway.
* On a USB stick only ``hotspot-psk`` is accepted (``import-usb``, called by
  beta-usb-update): a USB port is easier to reach than the boot medium, and
  the hotspot grants the provisioning API but no shell.
"""

import argparse
import base64
import logging
import os
import pwd
import socket
import sys
import tempfile
from pathlib import Path

log = logging.getLogger("beta-access")

IMAGE_KEYS = "/usr/share/beta-access/authorized_keys"
REVOKED_KEYS = "/usr/share/beta-access/revoked_keys"
BOOT_PROVISION = "/boot/beta-provision"
PSK_FILE = "/data/beta-netd/hotspot-psk"
SERIAL_FILE = "/sys/firmware/devicetree/base/serial-number"
HOSTNAME_FILE = "/etc/hostname"
BASE_HOSTNAME = "beta-robot"

BEGIN = "# >>> beta-image keys: managed by beta-access, replaced on every boot >>>"
END = "# <<< beta-image keys <<<"

KEY_TYPES = {
    "ssh-ed25519", "ssh-rsa",
    "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
}


# --------------------------------------------------------------------------
# pure helpers (unit tested)
# --------------------------------------------------------------------------

def key_blob(line):
    """The base64 key blob of an authorized_keys line, or None if it has none.

    Options before the key type (``from="..." ssh-ed25519 AAAA...``) are
    allowed; the blob must decode and name the same key type.
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    tokens = line.split()
    for i, tok in enumerate(tokens[:-1]):
        if tok in KEY_TYPES:
            blob = tokens[i + 1]
            try:
                raw = base64.b64decode(blob, validate=True)
            except ValueError:
                return None
            n = int.from_bytes(raw[:4], "big")
            if len(raw) < 4 + n or raw[4:4 + n] != tok.encode():
                return None
            return blob
    return None


def key_lines(text):
    """Valid key lines of ``text`` (comments, junk and duplicates dropped)."""
    seen, out = set(), []
    for line in (text or "").splitlines():
        blob = key_blob(line)
        if blob and blob not in seen:
            seen.add(blob)
            out.append(line.strip())
    return out


def split_managed(text):
    """Split authorized_keys into (managed block lines, device lines)."""
    managed, device, inside = [], [], False
    for line in (text or "").splitlines():
        if line.strip() == BEGIN:
            inside = True
        elif line.strip() == END:
            inside = False
        elif inside:
            managed.append(line)
        else:
            device.append(line)
    return managed, device


def merge_authorized_keys(current, image_keys, revoked=""):
    """New authorized_keys: managed block from the image, then device keys.

    Revoked keys are removed everywhere. Device lines (including comments) are
    otherwise kept verbatim.
    """
    gone = {key_blob(l) for l in key_lines(revoked)}
    _, device = split_managed(current)
    managed = [l for l in key_lines(image_keys) if key_blob(l) not in gone]
    device = [l for l in device if key_blob(l) not in gone]
    while device and not device[-1].strip():
        device.pop()
    out = [BEGIN] + managed + [END] + device
    return "\n".join(out) + "\n"


def add_device_keys(current, new_keys, revoked=""):
    """Append ``new_keys`` to the device part unless present or revoked.

    Returns (new text, number of keys added).
    """
    gone = {key_blob(l) for l in key_lines(revoked)}
    present = {key_blob(l) for l in (current or "").splitlines()} - {None}
    added = [l for l in key_lines(new_keys) if key_blob(l) not in present | gone]
    text = current or ""
    if added:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n".join(added) + "\n"
    return text, len(added)


def valid_psk(psk):
    """WPA2 passphrase: 8..63 printable ASCII characters."""
    return (isinstance(psk, str) and 8 <= len(psk) <= 63
            and all(32 <= ord(c) <= 126 for c in psk))


def read_psk(path):
    """First line of a hotspot-psk file, or None if missing or invalid."""
    try:
        lines = Path(path).read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    psk = lines[0].rstrip("\r") if lines else ""
    return psk if valid_psk(psk) else None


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


def read_text(path):
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        return ""


def robot_hostname(current, serial, base=BASE_HOSTNAME):
    """``beta-robot-xxxx`` (last 4 serial characters, like the hotspot SSID).

    Only the image default is replaced: a name somebody chose is kept.
    """
    suffix = "".join(c for c in serial if c.isascii() and c.isalnum())[-4:].lower()
    if current != base or not suffix:
        return current
    return f"{base}-{suffix}"


def apply_hostname(hostname_file, serial_file, sethostname=socket.sethostname):
    """Make the hostname unique per robot, so ``<name>.local`` does not collide."""
    current = read_text(hostname_file).strip()
    serial = read_text(serial_file).rstrip("\0").strip()
    name = robot_hostname(current, serial)
    if name != current:
        Path(hostname_file).write_text(name + "\n")
        sethostname(name)
        log.info("hostname set to %s", name)
    return name


def import_psk(src_dir, psk_file):
    """Copy ``src_dir/hotspot-psk`` to ``psk_file``. True if imported."""
    src = Path(src_dir) / "hotspot-psk"
    if not src.exists():
        return False
    psk = read_psk(src)
    if psk is None:
        log.error("%s: hotspot password must be 8-63 printable ASCII characters, ignored", src)
        return False
    write_private(psk_file, psk + "\n")
    log.info("hotspot password set from %s", src)
    return True


def import_boot(src_dir, auth_file, psk_file, revoked=""):
    """Import a boot-partition provisioning directory, then delete its secrets."""
    src = Path(src_dir)
    if not src.is_dir():
        return []
    done = []
    keys = src / "authorized_keys"
    if keys.exists():
        text, n = add_device_keys(read_text(auth_file), read_text(keys), revoked)
        if n:
            write_private(auth_file, text)
        log.info("added %d SSH key(s) from %s", n, keys)
        done.append(f"keys:{n}")
        keys.unlink(missing_ok=True)
    if (src / "hotspot-psk").exists():
        if import_psk(src, psk_file):
            done.append("psk")
        (src / "hotspot-psk").unlink(missing_ok=True)
    return done


def import_usb(src_dir, psk_file):
    """A USB stick may only set the hotspot password (it is mounted read-only)."""
    src = Path(src_dir)
    if (src / "authorized_keys").exists():
        log.warning("%s: SSH keys are only accepted from the boot partition, ignored",
                    src / "authorized_keys")
    return import_psk(src, psk_file)


def root_auth_file():
    return os.path.join(pwd.getpwnam("root").pw_dir, ".ssh", "authorized_keys")


def sync(auth_file, image_keys_file, revoked_file, boot_dir, psk_file):
    revoked = read_text(revoked_file)
    import_boot(boot_dir, auth_file, psk_file, revoked)
    current = read_text(auth_file)
    new = merge_authorized_keys(current, read_text(image_keys_file), revoked)
    if new != current:
        Path(auth_file).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(Path(auth_file).parent, 0o700)
        write_private(auth_file, new)
    n_image = len(split_managed(new)[0])
    n_device = len(key_lines("\n".join(split_managed(new)[1])))
    log.info("authorized_keys: %d image key(s), %d device key(s)", n_image, n_device)
    if n_image + n_device == 0:
        log.warning("no SSH keys: SSH login is impossible until keys are provisioned "
                    "(see docs/access.md)")
    return new


def main(argv=None):
    ap = argparse.ArgumentParser(prog="beta-access", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="import boot provisioning and refresh authorized_keys (boot)")
    u = sub.add_parser("import-usb", help="set the hotspot password from a USB provisioning dir")
    u.add_argument("dir")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.cmd == "sync":
        try:
            apply_hostname(HOSTNAME_FILE, SERIAL_FILE)
        except OSError as exc:                   # never block SSH key setup
            log.error("cannot set hostname: %s", exc)
        sync(root_auth_file(), IMAGE_KEYS, REVOKED_KEYS, BOOT_PROVISION, PSK_FILE)
        return 0
    return 0 if import_usb(args.dir, PSK_FILE) else 1


if __name__ == "__main__":
    sys.exit(main())
