# meta-beta

Yocto BSP and application layer for the **Beta humanoid robot** project.
Targets the Raspberry Pi 5 / Compute Module 5 with a dual A/B
[RAUC](https://rauc.io) OTA layout.

* Yocto Project **6.0 "wrynose"** (LTS, supported until April 2030)
* Distro: `beta-os` (systemd, Wayland, RAUC, ROS 2 Lyrical)
* Machine: `raspberrypi5` (ships the CM5 device trees)
* Image: `beta-image`, OTA bundle: `update-bundle`

The build environment is described by [`beta-os.conf.json`](beta-os.conf.json)
and driven by [`bitbake-setup`](https://docs.yoctoproject.org/bitbake/dev/bitbake-user-manual/bitbake-user-manual-environment-setup.html).
There is no hand-edited `local.conf` / `bblayers.conf` and no poky checkout.

## Structure: OS, platform, robot

| Layer | Contains | Changes with |
|---|---|---|
| `meta-beta-core` | distro, image, bundle, network/access/health services, middleware | nothing: shared by all robots |
| `meta-beta-rpi` | Raspberry Pi boot chain, A/B layout, WiFi firmware | the board family |
| `meta-robot-beta2` | Beta 2 (CM5): DSI touch panel, I2C overlays, servo software | that robot |
| `meta-robot-beta` | Beta (Raspberry Pi 4B) | that robot |

`beta-os.conf.json` has one configuration per robot (`beta2`, `beta1`); each
picks a machine, the platform layer and one robot layer. See
[docs/porting.md](docs/porting.md) to add a robot or a platform.

## Quick start

Everything runs inside a Debian 13 container so the result does not depend on
the host distribution (rolling distros with a very new GCC/glibc break
Yocto native builds). Requirements: `podman`, `git`, ~150 GB free disk.

```sh
git clone git@github.com:BETA-KNH/meta-beta.git ~/git/meta-beta
cd ~/git/meta-beta

# 1. build host container
podman build -t beta-yocto:trixie -f tools/Containerfile tools

# 2. bitbake-setup tool (BitBake 2.18 matches wrynose)
git clone -b 2.18 https://git.openembedded.org/bitbake ~/yocto/bitbake

# 3. fetch all layers and create ~/yocto/bitbake-builds/beta2
#    (bitbake-setup creates bitbake-builds/ in the current directory)
(cd ~/yocto && ~/git/meta-beta/tools/in-container.sh bitbake-setup init --non-interactive \
    ~/git/meta-beta/beta-os.conf.json beta2)

# 4. build
tools/bb beta-image
```

Results land in
`~/yocto/bitbake-builds/beta2/build/tmp/deploy/images/raspberrypi5/`
(`beta-image-raspberrypi5.rootfs.wic.bz2` + `.wic.bmap` for flashing).

A cold build of the full image is long (many hours on 6 cores) and large. For
that, run it detached so it does not depend on your shell, and save disk with
the `rm-work` fragment:

```sh
BB_CMD=bitbake-config-build tools/bb enable-fragment meta-beta-core/beta/rm-work
BETA_DETACH=1 tools/bb -k beta-image        # follow: podman logs -f beta-build-beta2
```

Environment variables understood by the helper scripts:

| Variable | Default | Meaning |
|---|---|---|
| `YOCTO_ROOT` | `~/yocto` | where bitbake, build dirs, downloads and sstate live |
| `DL_DIR` | `$YOCTO_ROOT/downloads` | source download cache (shared between builds) |
| `SSTATE_DIR` | `$YOCTO_ROOT/sstate-cache` | shared state cache |
| `BETA_SETUP` | `beta2` | which bitbake-setup directory `tools/bb` uses |
| `BETA_DETACH` | unset | `1` = run the container in the background (`beta-build-<setup>`) |
| `BB_CMD` | `bitbake` | run another tool, e.g. `BB_CMD=bitbake-layers tools/bb show-layers` |

`tools/in-container.sh <cmd>` runs any command in the container, e.g. a shell:
`tools/in-container.sh bash`.

## Layers

All layers use their `wrynose` branch unless noted. `bitbake-setup` records the
exact commits it checked out; the set used for the last verified build is
committed as [`beta-os.revisions.json`](beta-os.revisions.json). For a
reproducible build pass it to `init`:

```sh
cd ~/yocto && ~/git/meta-beta/tools/in-container.sh bitbake-setup init --non-interactive \
    --source-overrides ~/git/meta-beta/beta-os.revisions.json \
    ~/git/meta-beta/beta-os.conf.json beta2
```

| Layer | Source | Used for |
|---|---|---|
| openembedded-core | git.openembedded.org | core (replaces poky; no poky distro is used) |
| meta-raspberrypi | git.yoctoproject.org | Pi 5 / CM5 BSP |
| meta-openembedded | git.openembedded.org | meta-oe, meta-python, meta-multimedia, meta-networking |
| meta-rauc | github.com/rauc | RAUC |
| meta-rauc-community | github.com/rauc (`master`) | `meta-rauc-raspberrypi` (U-Boot A/B boot) |
| meta-qt6 | code.qt.io (`6.11`) | Qt 6 |
| meta-wayland | codeberg.org/flk | cage and friends |
| meta-webkit | github.com/Igalia | WPE WebKit + Cog browser |
| meta-ros | github.com/ros | ROS 2 Lyrical (`meta-ros-common`, `meta-ros2`, `meta-ros2-lyrical`) |
| **meta-beta-core, meta-beta-rpi, meta-robot-\*** | this repo | OS, platform and robot layers |

## Configuration fragments

Settings that used to live in `local.conf` are now configuration fragments
(`conf/fragments/`). `beta-os.conf.json` enables `machine/raspberrypi5`,
`distro/beta-os`, the platform and robot fragments, and `meta-beta-core/beta/build-defaults`. To add more:

```sh
BB_CMD=bitbake-config-build tools/bb list-fragments
BB_CMD=bitbake-config-build tools/bb enable-fragment core/yocto/root-login-with-empty-password
```

(For a passwordless root login on the serial console during development. SSH
is always key-only; see [docs/access.md](docs/access.md).)

## Tests

Pure-Python logic of the network daemon is unit tested without a build:

```sh
python3 -I -m unittest discover -s tests
```

## Access to a robot

Root logs in over SSH with keys only; there is no root password. Team keys
are baked in from `meta-beta-core/recipes-core/beta-access/files/authorized_keys` and rotated
by updates. A new robot is provisioned by writing its hotspot password and
your key to the boot partition after flashing:

```sh
tools/beta-credentials provision /run/media/$USER/boot --key ~/.ssh/id_ed25519.pub
```

Details, lost passwords, key rotation and the RAUC key setup:
[docs/access.md](docs/access.md).

## Network provisioning and offline updates

`beta-netd` (see [docs/spec-network-and-updates.md](docs/spec-network-and-updates.md))
raises a per-device WPA2 hotspot when no known WiFi is reachable, serves a small
web UI at `http://10.42.0.1/` to add WiFi networks and upload RAUC bundles, and
a udev rule installs `*.raucb` bundles found on USB sticks.

## Files not tracked in git

* **RAUC signing key** in `files/rauc-keys/` (`*.pem` is gitignored).
  `update-bundle` needs `signing.key.pem` and `signing.cert.pem` (or set
  `RAUC_KEY_FILE`/`RAUC_CERT_FILE`). Devices only accept bundles whose signing
  certificate chains to a CA in `meta-beta-core/recipes-core/rauc/files/ca.cert.pem`. Create
  the CAs and the signing key with `tools/rauc-keys` (see
  [docs/access.md](docs/access.md#rauc-keys)). The example keys shipped in
  meta-rauc-community are public: never use them for real devices.

* **Hotspot salt** `meta-beta-core/recipes-networking/beta-netd/files/ap-salt` (gitignored,
  legacy, not recommended): image-wide secret from which every robot's hotspot
  password is derived. It ships in every image, bundle and package, so one
  leak exposes all hotspots. Provision per-robot passwords instead.

* **WiFi profiles** in `meta-beta-core/recipes-core/networking/files/*.nmconnection`
  (gitignored, contain passwords). Every profile found there is installed into
  `/etc/NetworkManager/system-connections/`; with none present the image still
  builds. Template:

  ```ini
  [connection]
  id=<id>
  type=wifi
  autoconnect=true

  [wifi]
  mode=infrastructure
  ssid=<SSID>

  [wifi-security]
  key-mgmt=wpa-psk
  psk=<password>

  [ipv4]
  method=auto

  [ipv6]
  method=auto
  ```

## Migration notes (scarthgap -> wrynose)

* Build system: manual poky + `bblayers.conf.example` replaced by
  `bitbake-setup` (`beta-os.conf.json`), `local.conf` replaced by fragments.
* poky / meta-yocto are no longer needed.
* Removed the host-toolchain workarounds for Arch/GCC 15+ (pseudo, mesa,
  virglrenderer, elfutils, binutils, dtc bbappends): the Debian 13 container
  makes them unnecessary and they were pinned to scarthgap versions.
* Removed the Chromium bbappend and the meta-browser, meta-clang and
  meta-lts-mixins layers: Chromium was not part of the image any more
  (`cog`/WPE WebKit is the browser). See git history if it needs to come back.
* Recipes now use `${UNPACKDIR}` instead of `${WORKDIR}` for fetched files.
* `meta-ros` and `meta-webkit` were required by the packagegroups but missing
  from the old README; they are now part of the config.

## Developing against a robot

See [docs/development.md](docs/development.md) (devtool deploy-target, SDK) and
[docs/boot-health.md](docs/boot-health.md) (what happens after an update).

## Flashing a robot

[docs/flashing.md](docs/flashing.md): CM5 eMMC on the CM5 IO Board (`tools/flash-cm5`).

## Building both robots

```sh
(cd ~/yocto && ~/git/meta-beta/tools/in-container.sh bitbake-setup init --non-interactive \
    ~/git/meta-beta/beta-os.conf.json beta1)
BETA_SETUP=beta1 tools/bb beta-image update-bundle
```

Each setup has its own build directory and output, so one never overwrites the
other; only downloads and the sstate cache are shared:

| Robot | Build directory | Images |
|---|---|---|
| Beta 2 | `~/yocto/bitbake-builds/beta2` | `build/tmp/deploy/images/raspberrypi5/` |
| Beta | `~/yocto/bitbake-builds/beta1` | `build/tmp/deploy/images/raspberrypi4-64/` |

Both can run at once (`BETA_DETACH=1`, one container per setup), but they share
CPU and RAM, so together they are not faster than one after the other. Do not
switch branches or edit layer files while a build runs; use a second
`git worktree` for that.
