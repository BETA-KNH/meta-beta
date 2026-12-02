# Adding a robot or a platform

## A new robot on a supported board

1. `meta-robot-<name>/conf/layer.conf` (copy `meta-robot-beta`).
2. `meta-robot-<name>/conf/fragments/robot/<name>.conf`: set `BETA_ROBOT`;
   optionally `BETA_HOSTNAME` (hostname and hotspot SSID prefix),
   `BETA_ROBOT_INSTALL` (packages), overlays and boot files.
3. Robot recipes (drivers, applications, `config.txt` additions) go in that layer.
4. Add a configuration to `beta-os.conf.json` and to the CI matrix.

## A new platform (another SoC family)

Create `meta-beta-<platform>` next to `meta-beta-rpi`. It must provide:

* a bootloader integration with RAUC (slot selection and boot attempt counting),
* an A/B partition layout with `/data` and `/home`,
* the RAUC `system.conf` for that layout,
* WiFi firmware, and a platform fragment setting `BETA_PLATFORM_INSTALL`,
* a flashing procedure.

Assumptions the core still makes, to check on a new board:

| Assumption | Where |
|---|---|
| serial number in `/sys/firmware/devicetree/base/serial-number` | beta-netd, beta-access |
| WiFi interface `wlan0`; AP+STA through a second interface (else `mode = fallback`) | beta-netd.conf, beta-health |
| kernel panic reboot and a hardware watchdog | beta-health |
| FAT boot partition mounted at `/boot` for provisioning | beta-access |

Only the Raspberry Pi platform exists, so these boundaries are untested against
a second SoC family.
