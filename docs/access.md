# Access to a robot: SSH keys, hotspot password, RAUC keys

## Robot names

On first boot the default hostname `beta-robot` becomes `beta-robot-xxxx` (last
4 serial characters, matching the hotspot SSID), so on a shared network each
robot is reachable as `beta-robot-xxxx.local` (avahi). A hostname you set
yourself is kept. A RAUC update brings a fresh rootfs, and the name is applied
again on its first boot. On the hotspot the panel is also at `http://beta.lan/`.

## Hotspot password (router style)

Every robot starts with the factory hotspot password `beta-robot` (`default_psk`
in `/etc/beta-netd.conf`) and an SSID unique to the robot, `beta-robot-XXXX`
(last 4 characters of the CM5 serial). The panel at `http://10.42.0.1/` warns
while the factory password is in use; change it under "Hotspot password".
The hotspot gives the panel only (status, WiFi, signed bundles), never a shell:
SSH needs a key. Reset a forgotten password with a USB stick or the boot
partition carrying `beta-provision/hotspot-psk` (see below); it replaces the
password and the factory default is not restored.

Password precedence: set by the owner (`/data/beta-netd/hotspot-psk`) > legacy
private image salt > factory default.

Robots are headless and have no Ethernet. You reach one through its own WiFi
hotspot (`beta-robot-XXXX`, XXXX = last 4 characters of the serial) or through
a network it has joined, then log in with **SSH keys only**.

## Trust model in one paragraph

* **SSH key = root.** There is no root password (none in the image, no
  password logins in dropbear). Losing all keys locks you out of SSH; the
  recovery path is physical (boot partition, below).
* **Hotspot password = provisioning API, not a shell.** Whoever knows it can
  join the hotspot, add WiFi networks and upload bundles that RAUC still
  verifies. That is why it may be printed on a label.
* **Physical access to the boot medium = everything.** There is no secure
  boot, so anybody holding the SD card / eMMC can replace the system anyway.
  Provisioning through the boot partition therefore adds no new risk.
* **RAUC signing key = all robots.** It is kept outside git; the root CAs are
  kept offline.

## Build: what goes into the image

| Item | Where | Tracked in git |
|---|---|---|
| Team SSH public keys | `meta-beta-core/recipes-core/beta-access/files/authorized_keys` | yes (public keys only) |
| Revoked SSH keys | `meta-beta-core/recipes-core/beta-access/files/revoked_keys` | yes |
| RAUC device keyring (CA certs) | `meta-beta-core/recipes-core/rauc/files/ca.cert.pem` | yes |
| RAUC signing key + cert | `files/rauc-keys/signing.{key,cert}.pem` or `RAUC_KEY_FILE`/`RAUC_CERT_FILE` | **no** |
| Lab WiFi profiles | `meta-beta-core/recipes-core/networking/files/*.nmconnection` | **no** |
| Hotspot salt (legacy) | `meta-beta-core/recipes-networking/beta-netd/files/ap-salt` | **no**, and not recommended |

Everything baked into the image is readable by anyone who gets the image, a
`.raucb` bundle or an `.ipk` from the package feed (`beta-feed.conf` serves
`deploy/ipk` over plain HTTP), and it is copied into `sstate-cache` and
`tmp/deploy`. Do not publish those. That is also why a shared hotspot salt is
a bad idea: one leaked bundle reveals every robot's hotspot password.

The build warns when `authorized_keys` has no key. Such an image only accepts
keys provisioned per robot.

## First access to a new robot

1. Flash `beta-image-raspberrypi5.rootfs.wic.bz2` (SD card, or eMMC through
   `rpiboot`) and keep the medium attached.
2. Mount its `boot` partition and run:

   ```sh
   tools/beta-credentials provision /run/media/$USER/boot --key ~/.ssh/id_ed25519.pub
   ```

   It writes `beta-provision/hotspot-psk` (random, e.g. `k7rm-x2qa-9fdh`, or
   `--psk`) and `beta-provision/authorized_keys`. Write the password on the
   robot's label.
3. Boot. `beta-access.service` imports both files and deletes them from the
   boot partition. Without a known WiFi network the hotspot comes up after
   1-2 minutes.
4. Join `beta-robot-XXXX` with the label password, then `ssh root@10.42.0.1`.
   Add the lab WiFi in the web UI at `http://10.42.0.1/` or with `nmtui`.

The first connection asks you to accept the host key. Host keys live in
`/data/dropbear` and survive updates, so a later "host key changed" warning
means something is wrong.

## Lost hotspot password, robot already assembled

Put a stick (FAT/ext4) into the robot, prepared with:

```sh
tools/beta-credentials provision /run/media/$USER/STICK      # random password
```

`beta-usb-update` imports `beta-provision/hotspot-psk`, restarts the hotspot
with it and raises the hotspot even if the robot is on a network. SSH keys on
a stick are ignored (a USB port is easier to reach than the boot medium). The
same stick may also carry a signed `*.raucb`.

Legacy images built with `files/ap-salt`: `tools/beta-credentials derive
<full serial> --salt-file files/ap-salt`. On the robot:
`beta-netd credentials` (shows the password and where it comes from).

## Rotating SSH keys

* **Team member joins**: add the public key to `beta-access/files/authorized_keys`,
  build and ship an update. On every boot the image keys replace a marked
  block in `/home/root/.ssh/authorized_keys`.
* **Team member leaves / laptop lost**: delete the key from
  `authorized_keys` and add it to `revoked_keys` (this also removes copies
  added with `ssh-copy-id` or provisioning), ship an update.
* **One robot only**: `ssh-copy-id root@robot` or boot-partition provisioning
  (`--no-psk --key ...`). Lines outside the marked block are kept.

## RAUC keys

The original signing key is lost, so devices with the old
`ca.cert.pem` (subject `Test Org rauc CA Development`) cannot be updated
any more and must be **reflashed once**. Set up the replacement once, on a
trusted machine:

```sh
tools/in-container.sh tools/rauc-keys init ~/beta-rauc-pki   # OpenSSL >= 3.4
cp ~/beta-rauc-pki/keyring.pem meta-beta-core/recipes-core/rauc/files/ca.cert.pem      # commit
cp ~/beta-rauc-pki/signing.{key,cert}.pem files/rauc-keys/               # never commit
```

* `keyring.pem` holds two independent root CAs (primary and backup). Store
  `ca-primary.key.pem` and `ca-backup.key.pem` with their passphrases offline
  in two different places (e.g. the team password manager and an encrypted
  stick in the lab safe), then delete them from the build machine.
* **Signing key rotation** (person leaves, key copied around): `tools/rauc-keys
  sign DIR signing-2` with the primary CA. Devices need no change.
* **Primary CA lost or compromised**: sign with the backup CA (`sign-backup`),
  then ship a keyring with the backup CA plus a fresh CA (from `tools/rauc-keys
  init` in a new directory) instead of the primary. No reflash needed as long
  as one CA survives.
* Certificates are valid 1970..9999 because robots may boot without correct
  time; validity is not used for rotation. A compromised signing key is
  removed by shipping a keyring without its CA. (RAUC CRLs exist but expire
  and would block offline updates.)

## Serial console

Messages appear on the serial consoles (115200 8N1, 3.3 V). On Beta 2 that
includes GPIO14 (TX, header pin 8), GPIO15 (RX, pin 10), ground pin 6.

Root has no password, so nobody can log in there by default. To get a root shell
without one, create `beta-serial-login` on the boot partition:

```sh
ssh root@<robot> touch /boot/beta-serial-login   # then reboot
SERIAL_LOGIN=1 tools/flash-cm5 write /dev/sdX    # or while flashing
```

If the robot cannot be reached over the network, create the file on a PC with the
eMMC exposed (docs/flashing.md). **Anyone who can reach the pins then has
root.** Delete the file to turn it off; it survives OS updates.

## Development shortcuts

`core/yocto/root-login-with-empty-password` still gives a passwordless root
on the serial console (UART). SSH stays key-only because dropbear runs with
`-s`. Never ship such an image.

## The old root password hash

The SHA-512 crypt hash formerly in `beta-image.bb` is in public git history
and forks; rewriting history would not remove those copies. Treat that password
as known: do not use it anywhere else, and reflash every robot (needed anyway
for the new RAUC keyring), which removes it from the devices.
