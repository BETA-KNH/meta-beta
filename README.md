# meta-beta

Yocto BSP and application layer for the **Beta humanoid robot** project.
Targets the Raspberry Pi 5 / Compute Module 5 with a dual A/B
[RAUC](https://rauc.io) OTA layout.

* Yocto Project **6.0 "wrynose"** (LTS, supported until April 2030)
* Distro: `beta-os` (systemd, Wayland, RAUC, ROS 2 Jazzy)
* Machine: `raspberrypi5` (ships the CM5 device trees)
* Image: `beta-image`, OTA bundle: `update-bundle`

The build environment is described by [`beta-os.conf.json`](beta-os.conf.json)
and driven by [`bitbake-setup`](https://docs.yoctoproject.org/bitbake/dev/bitbake-user-manual/bitbake-user-manual-environment-setup.html).
There is no hand-edited `local.conf` / `bblayers.conf` and no poky checkout.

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

# 3. fetch all layers and create the build directory
tools/in-container.sh bitbake-setup init --non-interactive \
    $PWD/beta-os.conf.json beta-os

# 4. build
tools/bb beta-image
```

Results land in
`~/yocto/bitbake-builds/beta-os/build/tmp/deploy/images/raspberrypi5/`
(`beta-image-raspberrypi5.rootfs.wic.bz2` + `.wic.bmap` for flashing).

A cold build of the full image is long (many hours on 6 cores) and large. For
that, run it detached so it does not depend on your shell, and save disk with
the `rm-work` fragment:

```sh
BB_CMD=bitbake-config-build tools/bb enable-fragment meta-beta/beta/rm-work
BETA_DETACH=1 tools/bb -k beta-image        # follow: podman logs -f beta-build
```

Environment variables understood by the helper scripts:

| Variable | Default | Meaning |
|---|---|---|
| `YOCTO_ROOT` | `~/yocto` | where bitbake, build dirs, downloads and sstate live |
| `DL_DIR` | `$YOCTO_ROOT/downloads` | source download cache (shared between builds) |
| `SSTATE_DIR` | `$YOCTO_ROOT/sstate-cache` | shared state cache |
| `BETA_SETUP` | `beta-os` | which bitbake-setup directory `tools/bb` uses |
| `BETA_DETACH` | unset | `1` = run the container in the background (`beta-build`) |
| `BB_CMD` | `bitbake` | run another tool, e.g. `BB_CMD=bitbake-layers tools/bb show-layers` |

`tools/in-container.sh <cmd>` runs any command in the container, e.g. a shell:
`tools/in-container.sh bash`.

## Layers

All layers use their `wrynose` branch unless noted. `bitbake-setup` records the
exact commits it checked out; the set used for the last verified build is
committed as [`beta-os.revisions.json`](beta-os.revisions.json). For a
reproducible build pass it to `init`:

```sh
tools/in-container.sh bitbake-setup init --non-interactive \
    --source-overrides $PWD/beta-os.revisions.json $PWD/beta-os.conf.json beta-os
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
| meta-ros | github.com/ros | ROS 2 Jazzy (`meta-ros-common`, `meta-ros2`, `meta-ros2-jazzy`) |
| **meta-beta** | this repo | distro, image, packagegroups, recipes |

## Configuration fragments

Settings that used to live in `local.conf` are now configuration fragments
(`conf/fragments/`). `beta-os.conf.json` enables `machine/raspberrypi5`,
`distro/beta-os` and `meta-beta/beta/build-defaults`. To add more:

```sh
BB_CMD=bitbake-config-build tools/bb list-fragments
BB_CMD=bitbake-config-build tools/bb enable-fragment core/yocto/root-login-with-empty-password
```

(For a passwordless root login during development; `beta-image` otherwise sets
a root password hash via `extrausers`.)

## Tests

Pure-Python logic of the network daemon is unit tested without a build:

```sh
python3 -m unittest discover -s tests
```

## Network provisioning and offline updates

`beta-netd` (see [docs/spec-network-and-updates.md](docs/spec-network-and-updates.md))
raises a per-device WPA2 hotspot when no known WiFi is reachable, serves a small
web UI at `http://10.42.0.1/` to add WiFi networks and upload RAUC bundles, and
a udev rule installs `*.raucb` bundles found on USB sticks.

## Files not tracked in git

* **RAUC signing keys** in `files/rauc-keys/` (`*.pem` is gitignored).
  `update-bundle` needs `development-1.key.pem` and `development-1.cert.pem`.
  Devices only accept bundles whose signing certificate chains to the CA
  tracked in `recipes-core/rauc/files/ca.cert.pem`, so you need the key pair
  that belongs to that CA. A freshly generated self-signed pair will **not**
  verify on devices.

  If the original key is lost, create a new CA + signing pair (for example
  with the `openssl-ca` helper from RAUC), replace `ca.cert.pem`, and reflash
  devices once so they trust the new CA. The example keys shipped in
  meta-rauc-community are public: use them only for throw-away test bundles,
  never for devices you care about.

* **Hotspot salt** `recipes-networking/beta-netd/files/ap-salt` (gitignored):
  private secret mixed into the per-device hotspot password. Without it a
  public default is used.

* **WiFi profiles** in `recipes-core/networking/files/*.nmconnection`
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
