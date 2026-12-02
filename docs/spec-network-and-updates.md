# Spec: robot-hosted network, WiFi provisioning and offline updates

Status: **implemented, untested on hardware** (branch
`feature/network-provisioning`): recipe `beta-netd`, `packagegroup-beta-network`,
persistent NetworkManager profiles. Logic is unit tested
(`python3 -m unittest discover -s tests`); everything radio-related must be
validated on a real CM5. Target: CM5 without Ethernet; WiFi is the only link.

## Problem

* The robot sometimes fails to join a specific WiFi network and there is no
  Ethernet to fall back on, so a failed join means no access and no OTA.
* Full software updates (RAUC A/B) must stay possible without a reliable link.

## Decisions

1. **The robot hosts its own network** (hotspot) used only for configuration,
   robot state and updates. Real-time/live traffic (control loop, camera) runs
   on the robot and is not routed over the hotspot, so hotspot load is not a
   concern.
2. **AP+STA from the start**: `wlan0` (client) plus a virtual `uap0` (AP) on
   the one radio. Both share a channel, so the hotspot follows the channel of
   the joined network (can be 5 GHz; 2.4 GHz-only clients may not see it).
3. **Hotspot lifecycle**
   * No known network reachable at boot: hotspot comes up and stays up.
   * Joined to a network: hotspot stays available for a grace period, then
     shuts down after N minutes without a connected client; it returns on
     demand (network lost, or explicit trigger) so it never adds idle load.
   * While the hotspot has no clients, periodically retry known networks
     (NetworkManager does not rescan on its own while an AP is active).
4. **SSID/password unique per device**, derived from the serial number
   (e.g. `beta-robot-<last 4 of serial>`), WPA2-PSK. No shared default secret.
5. **Provisioning UI**: small service in `meta-beta` (Python, talks to
   NetworkManager over D-Bus), reachable at `http://10.42.0.1` and
   `beta-robot.local`. Functions: list/scan networks, add a profile, show robot
   state, upload a RAUC bundle. A failed new profile falls back to the hotspot
   instead of leaving the robot unreachable.
6. **WiFi reliability fixes in the image**: set regulatory domain (`PL`),
   review NetworkManager WiFi settings (MAC randomisation, power save, PMF),
   keep logs from `NetworkManager` / `wpa_supplicant` queryable for diagnosis.
7. **Updates without a reliable link**
   * Install from USB stick: udev + service runs `rauc install` on a bundle
     found on removable media.
   * Bundle upload through the provisioning UI.
   * Keep `verity` bundles and enable streaming install over HTTP with resume.
   * Existing A/B layout provides automatic rollback.

## Open points

* `brcmfmac` AP+STA behaviour (virtual interface creation, channel switching)
  can only be validated on real CM5 hardware; keep a plain "AP only when no
  network" mode as a fallback switch.
* Bundle signing: devices verify against `meta-beta-core/recipes-core/rauc/files/ca.cert.pem`;
  a matching signing key is needed to produce installable bundles.

## Hardware notes for the next PCB revision

* CM5 has the Gigabit Ethernet PHY on the module; only a magjack/RJ45 (or PoE)
  is needed on the carrier board.
* Provide a connector for an external WiFi antenna and a USB port reachable
  for update sticks / USB-Ethernet adapters.

## Implementation map

| Piece | Where |
|---|---|
| Daemon, HTTP API, policy | `meta-beta-core/recipes-networking/beta-netd/files/beta_netd.py` (installed as `/usr/sbin/beta-netd`) |
| Web UI (offline, no external assets) | `.../files/index.html` -> `/usr/share/beta-netd/` |
| Config | `/etc/beta-netd.conf` (`mode`, `country`, `grace_s`, `idle_off_s`, `allow_lan`, ...) |
| USB update | `90-beta-usb-update.rules` -> `beta-usb-update@<part>.service` -> `/usr/libexec/beta-usb-update` |
| Persistent WiFi profiles | `networkmanager_%.bbappend`: `/etc/NetworkManager/system-connections` -> `/data/NetworkManager/system-connections`; baked-in profiles in `/usr/lib/NetworkManager/system-connections` |
| Regulatory domain | `iw reg set <country>` at daemon start + `wireless-regdb-static` |
| Tests | `tests/test_beta_netd.py` |

Behaviour notes:

* `beta-netd credentials` prints the hotspot SSID/password of a robot (for a
  label); `beta-netd hotspot-on` asks the running daemon to raise the hotspot
  while the robot is on a network.
* Hotspot password: provisioned per robot (`/data/beta-netd/hotspot-psk`,
  written by `tools/beta-credentials provision`, see [access.md](access.md));
  otherwise base32(sha256(`salt:serial`))[:12] with the legacy image salt or a
  random per-device salt.
* The API is reachable from the hotspot subnet and loopback only
  (`allow_lan = true` to change). Uploaded bundles are only accepted by RAUC if
  signed for the keyring on the device. Uploads are staged in `/home/.beta-update`; the
  home partition is grown to the whole disk by `rauc-grow-data-part` on first boot
  (`/data` itself stays a fixed 100 MB and is too small for bundles).
* In `apsta` mode a failed virtual-interface bring-up automatically degrades
  to `fallback` mode.

## Security model of the HTTP API

* Reachable only from the hotspot subnet and loopback (`allow_lan = false`).
  Anyone on the hotspot already holds the WPA2 password, which is the
  authentication; the API itself has no login.
* Anti DNS-rebinding: the `Host` header must be an IP literal or a local name.
* Anti CSRF: every POST needs the custom header `X-Beta-Request: 1` (forces a
  CORS preflight that is never granted) and a same-origin `Origin` if sent.
* Hotspot password: provisioned per robot from the boot partition or a USB
  stick (`beta-access`, [access.md](access.md)). Fallbacks: derivation from
  the legacy image salt (`files/ap-salt`, discouraged: it ships in every image
  and bundle) or from a random per-device secret in `/data/beta-netd/salt`.
  There is never a public default. `beta-netd credentials` shows the password
  and its source. The SSID shows the last 4 serial characters so robots can be
  told apart. SSH is key-only, so the hotspot password never grants a shell.
* Uploads: one update at a time (claimed under a lock before any byte is
  written), unique 0600 temp file, size checked against free space, socket
  timeouts, `Content-Length` validated. RAUC verifies the bundle signature.

## To verify on hardware

* `iw dev wlan0 interface add uap0 type __ap` works on the CM5 module and the
  hotspot starts while `wlan0` is associated; hotspot follows the STA channel.
* NetworkManager picks up profiles from `/usr/lib/NetworkManager/system-connections`
  and the `/data` redirect survives an A/B switch.
* USB stick with a signed `*.raucb` installs and reboots.
