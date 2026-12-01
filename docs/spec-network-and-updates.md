# Spec: robot-hosted network, WiFi provisioning and offline updates

Status: **planned** (to be implemented after the first successful wrynose
`beta-image` build). Target: CM5 without Ethernet; WiFi is the only link.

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
* Bundle signing: devices verify against `recipes-core/rauc/files/ca.cert.pem`;
  a matching signing key is needed to produce installable bundles.

## Hardware notes for the next PCB revision

* CM5 has the Gigabit Ethernet PHY on the module; only a magjack/RJ45 (or PoE)
  is needed on the carrier board.
* Provide a connector for an external WiFi antenna and a USB port reachable
  for update sticks / USB-Ethernet adapters.
